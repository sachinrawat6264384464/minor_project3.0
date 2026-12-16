"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest, ApiError } from "@/lib/api";
import { Project } from "@/types";

export default function ChatEntryPage() {
  const router = useRouter();
  const [loading, setLoading] = useState(true);
  const [title, setTitle] = useState("");
  const [topic, setTopic] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [authRequired, setAuthRequired] = useState(false);

  useEffect(() => {
    const resolveProject = async () => {
      try {
        const projects = await apiRequest<Project[]>("/projects");
        if (projects.length > 0) {
          router.replace(`/chat/${projects[0].id}`);
          return;
        }
      } catch (err: any) {
        if (err instanceof ApiError && err.status === 401) {
          setAuthRequired(true);
        }
      } finally {
        setLoading(false);
      }
    };
    resolveProject();
  }, [router]);

  const handleCreateAndOpenChat = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !topic.trim()) return;
    try {
      setCreating(true);
      setCreateError(null);
      const created = await apiRequest<Project>("/projects", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          research_topic: topic.trim(),
          primary_question: "What are the main findings, methods, and gaps in this literature?",
        }),
      });
      window.dispatchEvent(new CustomEvent("researchlens:workspace-updated", { detail: { projectId: created.id } }));
      router.push(`/chat/${created.id}`);
    } catch (err: any) {
      setCreateError("Failed to create workspace: " + (err?.message || err));
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />
        <div className="flex-1 flex p-4 sm:p-6 md:p-8 items-center justify-center">
        {loading ? (
          <p className="text-sm text-slate-600 font-medium">Loading Research Chat...</p>
        ) : authRequired ? (
          <div className="glass-royal-card max-w-md w-full p-5 sm:p-8 rounded-2xl text-center space-y-4">
            <h1 className="text-lg sm:text-xl font-bold text-slate-900">Sign In Required</h1>
            <p className="text-xs text-slate-600">Sign in first to access your Research Assistant Chat and saved papers.</p>
            <Link href="/?auth=login" className="inline-block px-5 py-2.5 rounded-xl bg-royal-600 text-white font-bold text-xs">
              Sign In
            </Link>
          </div>
        ) : (
          <div className="glass-royal-card max-w-lg w-full p-5 sm:p-8 rounded-2xl space-y-5">
            <div>
              <h1 className="text-lg sm:text-xl font-bold text-slate-900">Start Research Chat</h1>
              <p className="text-xs text-slate-500 mt-1">Create a project workspace first, then upload PDFs or search and save papers to chat.</p>
            </div>

            <form onSubmit={handleCreateAndOpenChat} className="space-y-3">
              {createError && (
                <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
                  {createError}
                </div>
              )}
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Project Title (e.g. Medical ViT Literature)"
                className="w-full px-4 py-2.5 text-sm rounded-xl border border-slate-300 bg-white text-slate-900 outline-none focus:border-royal-600"
              />
              <input
                type="text"
                required
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                placeholder="Research Topic (e.g. Vision Transformers)"
                className="w-full px-4 py-2.5 text-sm rounded-xl border border-slate-300 bg-white text-slate-900 outline-none focus:border-royal-600"
              />
              <button
                type="submit"
                disabled={creating}
                className="w-full py-2.5 rounded-xl bg-royal-600 hover:bg-royal-700 text-white font-bold text-sm disabled:opacity-50"
              >
                {creating ? "Creating Workspace..." : "Create Workspace & Open Chat"}
              </button>
            </form>

            <div className="pt-3 border-t border-slate-200 flex items-center justify-between text-xs text-slate-600">
              <span>Want to search online papers first?</span>
              <Link href="/papers" className="font-bold text-royal-600 hover:underline">
                Open Paper Discovery
              </Link>
            </div>
          </div>
        )}
        </div>
      </div>
    </div>
  );
}
