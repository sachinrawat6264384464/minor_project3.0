"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, ApiError } from "@/lib/api";
import { notifyWorkspaceUpdated } from "@/lib/workspaceSession";
import { useWorkspaceStore } from "@/lib/workspaceStore";
import { Project } from "@/types";

export default function DashboardPage() {
  const storeProjects = useWorkspaceStore((s) => s.projects);
  const storeHasFetched = useWorkspaceStore((s) => s.hasFetchedOnce);
  const hydrateFromSession = useWorkspaceStore((s) => s.hydrateFromSession);
  const prependProject = useWorkspaceStore((s) => s.prependProject);

  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isUnauthenticated, setIsUnauthenticated] = useState(false);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  
  // Form State
  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");
  const [question, setQuestion] = useState("");

  useEffect(() => {
    hydrateFromSession();
    fetchProjects();
  }, [hydrateFromSession]);

  useEffect(() => {
    if (storeProjects.length > 0 && projects.length === 0) {
      setProjects(storeProjects);
      setLoading(false);
    } else if (storeHasFetched && loading && storeProjects.length === 0) {
      setLoading(false);
    }
  }, [storeProjects, storeHasFetched, projects.length, loading]);

  const fetchProjects = async () => {
    try {
      if (projects.length === 0 && storeProjects.length === 0) {
        setLoading(true);
      }
      setError(null);
      setIsUnauthenticated(false);
      let data: Project[];
      try {
        data = await apiRequest<Project[]>("/projects");
      } catch (firstErr) {
        if (firstErr instanceof ApiError && firstErr.status === 401) {
          throw firstErr;
        }
        await new Promise((r) => setTimeout(r, 600));
        data = await apiRequest<Project[]>("/projects");
      }
      setProjects(data);
    } catch (err: any) {
      setProjects([]);
      if (err instanceof ApiError && err.status === 401) {
        setIsUnauthenticated(true);
        setError("Authentication required. Please sign in to access your research projects.");
      } else {
        setError(err?.message || "Failed to load projects from the backend API.");
      }
    } finally {
      setLoading(false);
    }
  };

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title || !topic) return;

    try {
      setCreateError(null);
      const newProj = await apiRequest<Project>("/projects", {
        method: "POST",
        body: JSON.stringify({
          title,
          research_topic: topic,
          primary_question: question
        })
      });
      setProjects([newProj, ...projects]);
      prependProject(newProj);
      notifyWorkspaceUpdated(newProj.id);
      setShowCreateModal(false);
      setTitle("");
      setTopic("");
      setQuestion("");
    } catch (err: any) {
      setCreateError("Failed to create project: " + (err?.message || err));
    }
  };

  const totalPapers = projects.reduce((acc, p) => acc + (p.paper_count || 0), 0);

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar />
      
      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-7xl mx-auto w-full">
          {/* Header Banner */}
          <div className="flex flex-col md:flex-row md:items-center justify-between mb-6 sm:mb-8 gap-3 sm:gap-4">
            <div>
              <h1 className="text-xl sm:text-2xl font-bold text-slate-900 tracking-tight">Research Dashboard</h1>
              <p className="text-xs sm:text-sm text-slate-500 mt-1">Manage active projects, paper collections, and research gap analyses.</p>
            </div>

            <button
              onClick={() => setShowCreateModal(true)}
              disabled={isUnauthenticated}
              className="px-4 py-2 sm:px-5 sm:py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-semibold text-xs sm:text-sm shadow-royal transition self-start disabled:opacity-50"
            >
              + Create New Project
            </button>
          </div>

          {/* API Error / Auth Prompt Banner */}
          {error && (
            <div className="mb-8 p-5 rounded-2xl bg-rose-50 border border-rose-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <h3 className="text-sm font-bold text-rose-900">Unable to Load Workspaces</h3>
                <p className="text-xs text-rose-700 mt-0.5">{error}</p>
              </div>
              {isUnauthenticated && (
                <Link
                  href="/?auth=login"
                  className="px-4 py-2 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-xs self-start sm:self-auto shrink-0"
                >
                  Sign In Now
                </Link>
              )}
            </div>
          )}

          {/* Stats Cards Row */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 sm:gap-6 mb-6 sm:mb-10">
            <div className="glass-royal-card p-4 sm:p-6 rounded-2xl">
              <div className="mb-2 sm:mb-3">
                <span className="text-[11px] sm:text-xs font-semibold text-slate-500 uppercase">Active Projects</span>
              </div>
              <p className="text-2xl sm:text-3xl font-extrabold text-slate-900">{loading ? "—" : projects.length}</p>
            </div>

            <div className="glass-royal-card p-4 sm:p-6 rounded-2xl">
              <div className="mb-2 sm:mb-3">
                <span className="text-[11px] sm:text-xs font-semibold text-slate-500 uppercase">Total Papers Saved</span>
              </div>
              <p className="text-2xl sm:text-3xl font-extrabold text-slate-900">{loading ? "—" : totalPapers}</p>
            </div>

            <div className="glass-royal-card p-4 sm:p-6 rounded-2xl">
              <div className="mb-2 sm:mb-3">
                <span className="text-[11px] sm:text-xs font-semibold text-slate-500 uppercase">Account Isolation</span>
              </div>
              <p className="text-base sm:text-lg font-extrabold text-slate-900">
                {isUnauthenticated ? "Signed Out" : "Authenticated"}
              </p>
            </div>
          </div>

          {/* Research Projects Grid */}
          <div className="mb-8">
            <h2 className="text-base sm:text-lg font-bold text-slate-900 mb-3 sm:mb-4">Your Research Projects</h2>

            {!loading && !error && projects.length === 0 ? (
              <div className="glass-royal-card p-6 sm:p-10 rounded-2xl text-center">
                <p className="text-sm font-bold text-slate-800 mb-1">No Research Projects Found</p>
                <p className="text-xs text-slate-500 mb-4">Create your first project workspace to save papers and ask research questions.</p>
                <button
                  onClick={() => setShowCreateModal(true)}
                  className="px-4 py-2 rounded-xl bg-royal-600 text-white font-semibold text-xs inline-block"
                >
                  + Create Project
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 sm:gap-6">
                {projects.map((proj) => (
                  <div key={proj.id} className="glass-royal-card p-4 sm:p-6 rounded-2xl hover:border-royal-500 transition-all">
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                      <span className="px-2.5 sm:px-3 py-1 rounded-full bg-royal-50 text-royal-700 font-semibold text-[11px] sm:text-xs border border-royal-200 max-w-full truncate">
                        {proj.research_topic}
                      </span>
                      <span className="text-[11px] sm:text-xs text-slate-400">
                        {new Date(proj.created_at).toLocaleDateString()}
                      </span>
                    </div>

                    <h3 className="text-base sm:text-lg font-bold text-slate-900 mb-1.5 sm:mb-2">{proj.title}</h3>
                    <p className="text-xs text-slate-600 mb-4 leading-relaxed line-clamp-2">
                      {proj.primary_question || proj.description || "No primary question specified."}
                    </p>

                    <div className="flex items-center justify-between pt-4 border-t border-slate-100">
                      <span className="text-xs font-semibold text-slate-600">
                        {proj.paper_count || 0} Ingested Papers
                      </span>

                      <div className="flex items-center gap-2">
                        <Link
                          href={`/workspace/${proj.id}`}
                          className="px-3.5 py-1.5 rounded-lg bg-royal-600 hover:bg-royal-700 text-white font-semibold text-xs transition"
                        >
                          Open Workspace
                        </Link>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </main>
      </div>

      {/* Create Project Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-center justify-center p-3 sm:p-4">
          <div className="bg-white text-black rounded-2xl max-w-lg w-full p-4 sm:p-6 shadow-2xl border border-royal-border max-h-[90vh] overflow-y-auto">
            <h3 className="text-base sm:text-lg font-bold text-slate-900 mb-4">Create New Research Project</h3>
            {createError && (
              <div className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
                {createError}
              </div>
            )}
            
            <form onSubmit={handleCreateProject} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Project Title *</label>
                <input
                  type="text"
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g. LLM Reasoning Bottlenecks in Medical QA"
                  className="w-full px-3.5 py-2 text-sm bg-white text-black placeholder:text-slate-400 border border-slate-300 rounded-xl outline-none focus:border-royal-600 focus:ring-2 focus:ring-royal-100"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Research Topic / Domain *</label>
                <input
                  type="text"
                  required
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                  placeholder="e.g. Natural Language Processing"
                  className="w-full px-3.5 py-2 text-sm bg-white text-black placeholder:text-slate-400 border border-slate-300 rounded-xl outline-none focus:border-royal-600 focus:ring-2 focus:ring-royal-100"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Primary Research Question</label>
                <textarea
                  rows={3}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="What core scientific hypothesis are you investigating?"
                  className="w-full px-3.5 py-2 text-sm bg-white text-black placeholder:text-slate-400 border border-slate-300 rounded-xl outline-none focus:border-royal-600 focus:ring-2 focus:ring-royal-100"
                />
              </div>

              <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:bg-slate-100"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-5 py-2 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-semibold text-xs shadow-royal"
                >
                  Create Project
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
