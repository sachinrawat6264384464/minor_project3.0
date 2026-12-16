"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { apiRequest, ApiError } from "@/lib/api";
import { useChatQueueStore } from "@/lib/chatQueueStore";
import { Project } from "@/types";

interface SidebarProps {
  projectId?: string;
}

export default function Sidebar({ projectId }: SidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [showProjectDropdown, setShowProjectDropdown] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [projectsError, setProjectsError] = useState(false);
  const [loadingProjects, setLoadingProjects] = useState(true);
  const [userName, setUserName] = useState<string>("Researcher");
  const [userRole, setUserRole] = useState<string>("Account");
  const activeChatState = useChatQueueStore((s) =>
    projectId ? s.byProject[projectId] : s.byProject[activeProject?.id || ""]
  );
  const isChatBusy = Boolean(activeChatState?.isProcessing || (activeChatState?.queue?.length ?? 0) > 0);

  useEffect(() => {
    const handleOpenDrawer = () => setMobileOpen(true);
    window.addEventListener("researchlens:open-mobile-sidebar", handleOpenDrawer);
    return () => window.removeEventListener("researchlens:open-mobile-sidebar", handleOpenDrawer);
  }, []);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname, projectId]);

  const fetchCurrentUser = useCallback(async () => {
    try {
      const me = await apiRequest<{ full_name?: string; username?: string; email?: string; role?: string }>("/auth/me");
      setUserName(me.full_name || me.username || me.email || "Researcher");
      setUserRole((me.role || "researcher").toUpperCase());
    } catch {
      // Leave default display if unauthenticated
    }
  }, []);

  const fetchProjects = useCallback(async (preferredId?: string) => {
    setLoadingProjects(true);
    setProjectsError(false);

    const loadWithRetry = async () => {
      try {
        return await apiRequest<Project[]>("/projects");
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          throw err;
        }
        await new Promise((r) => setTimeout(r, 600));
        return await apiRequest<Project[]>("/projects");
      }
    };

    try {
      const data = await loadWithRetry();
      setProjects(data);
      const targetId = projectId || preferredId;
      if (targetId) {
        const found = data.find((p) => p.id === targetId);
        if (found) {
          setActiveProject(found);
          return;
        }
      }
      if (data.length > 0) {
        setActiveProject((prev) => {
          if (prev) {
            const refreshed = data.find((p) => p.id === prev.id);
            if (refreshed) return refreshed;
          }
          return data[0];
        });
      } else {
        setActiveProject(null);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setProjects([]);
        setActiveProject(null);
      } else {
        setProjectsError(true);
      }
    } finally {
      setLoadingProjects(false);
    }
  }, [projectId]);

  useEffect(() => {
    fetchCurrentUser();
    fetchProjects();
  }, [fetchCurrentUser, fetchProjects]);

  useEffect(() => {
    const handleWorkspaceUpdated = (evt: Event) => {
      const customEvt = evt as CustomEvent<{ projectId?: string }>;
      fetchProjects(customEvt?.detail?.projectId);
    };
    window.addEventListener("researchlens:workspace-updated", handleWorkspaceUpdated);
    return () => {
      window.removeEventListener("researchlens:workspace-updated", handleWorkspaceUpdated);
    };
  }, [fetchProjects]);

  const handleLogout = () => {
    if (typeof window !== "undefined") {
      localStorage.removeItem("token");
      localStorage.removeItem("user");
    }
    router.push("/?auth=login");
  };

  const currentProjId = projectId || activeProject?.id || "";

  const mainNavItems = [
    { label: "Dashboard", href: "/dashboard" },
    { label: "Global Paper Discovery", href: "/papers" },
    { label: "Paper Comparison", href: "/compare" },
    { label: "Literature Reports", href: "/reports" },
  ];

  const projectNavItems = [
    {
      label: "Workspace & PDF Upload",
      href: currentProjId ? `/workspace/${currentProjId}` : "/workspace",
    },
    {
      label: "Research Chat",
      href: currentProjId ? `/chat/${currentProjId}` : "/chat",
    },
    {
      label: "Research Gap Finder",
      href: currentProjId ? `/research-gaps/${currentProjId}` : "/dashboard",
    },
  ];

  const sidebarBody = (isMobileDrawer: boolean) => (
    <>
      <div className="flex flex-col min-h-0 flex-1 overflow-hidden">
        {/* Brand Header */}
        <div className="flex items-start justify-between gap-2 mb-5 px-2 shrink-0">
          <Link href="/dashboard" onClick={() => setMobileOpen(false)} className="block min-w-0">
            <h1 className="font-extrabold text-white text-base sm:text-lg leading-tight tracking-tight">ResearchLens.ai</h1>
            <p className="text-[10px] sm:text-[11px] text-royal-400 font-semibold uppercase tracking-wider">AI Research Platform</p>
          </Link>

          {isMobileDrawer && (
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="px-2.5 py-1 rounded-lg bg-royal-800 text-white border border-royal-700 text-[11px] font-bold shrink-0"
            >
              Close
            </button>
          )}
        </div>

        {/* Active Project Switcher Dropdown */}
        <div className="relative mb-5 shrink-0">
          <div className="px-2 flex items-center justify-between mb-1.5">
            <label className="text-[10px] font-bold text-royal-400 uppercase tracking-wider">
              Active Workspace
            </label>
            {activeProject && (
              <span
                title={`${activeProject.paper_count ?? 0} paper(s) in workspace`}
                className="px-2 py-0.5 rounded-full bg-royal-600/80 border border-royal-400/40 text-[10px] font-bold text-white"
              >
                {activeProject.paper_count ?? 0} {(activeProject.paper_count ?? 0) === 1 ? "paper" : "papers"}
              </span>
            )}
          </div>
          
          <button
            onClick={() => setShowProjectDropdown(!showProjectDropdown)}
            className="w-full px-3 py-2.5 rounded-xl bg-royal-800/80 hover:bg-royal-800 text-left border border-royal-700/60 flex items-center justify-between text-xs text-white transition shadow-sm"
          >
            <div className="truncate pr-2 min-w-0">
              <p className="font-bold text-white truncate">{activeProject?.title || "No Active Project"}</p>
              <p className="text-[10px] text-royal-300 truncate">{activeProject?.research_topic || "Select or create project"}</p>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {activeProject && (
                <span className="min-w-[20px] h-5 px-1.5 rounded-full bg-royal-600 text-[10px] font-extrabold text-white inline-flex items-center justify-center">
                  {activeProject.paper_count ?? 0}
                </span>
              )}
              <span className="text-[10px] text-royal-300">{showProjectDropdown ? "▲" : "▼"}</span>
            </div>
          </button>

          {showProjectDropdown && (
            <div className="absolute top-full left-0 right-0 mt-2 bg-royal-900 border border-royal-700 rounded-xl shadow-2xl p-2 z-50 space-y-1 max-h-60 overflow-y-auto">
              {projectsError ? (
                <button
                  type="button"
                  onClick={() => fetchProjects()}
                  className="w-full text-left px-3 py-2 rounded-lg text-xs text-rose-200 hover:bg-royal-800"
                >
                  Unable to reach backend. Tap to retry
                </button>
              ) : loadingProjects && projects.length === 0 ? (
                <p className="px-3 py-2 text-xs text-royal-300">Loading workspaces...</p>
              ) : projects.length === 0 ? (
                <Link
                  href="/dashboard"
                  onClick={() => {
                    setShowProjectDropdown(false);
                    setMobileOpen(false);
                  }}
                  className="block px-3 py-2 rounded-lg text-xs text-royal-200 hover:bg-royal-800"
                >
                  Create a project on Dashboard
                </Link>
              ) : (
                projects.map((p) => (
                  <button
                    key={p.id}
                    onClick={() => {
                      setActiveProject(p);
                      setShowProjectDropdown(false);
                      setMobileOpen(false);
                      router.push(`/workspace/${p.id}`);
                    }}
                    className={`w-full text-left px-3 py-2 rounded-lg text-xs transition flex items-center justify-between gap-2 ${
                      p.id === currentProjId ? "bg-royal-600 text-white font-bold" : "text-slate-300 hover:bg-royal-800"
                    }`}
                  >
                    <div className="min-w-0">
                      <p className="truncate font-semibold">{p.title}</p>
                      <p className="text-[10px] opacity-75 truncate">{p.research_topic}</p>
                    </div>
                    <span className="px-1.5 py-0.5 rounded-full bg-black/25 text-[10px] font-bold shrink-0">
                      {p.paper_count ?? 0}
                    </span>
                  </button>
                ))
              )}
            </div>
          )}
        </div>

        <div className="flex-1 overflow-y-auto pr-1 space-y-5">
          {/* Navigation Section 1: Main Platform */}
          <div className="space-y-1">
            <p className="px-3 text-[10px] font-bold text-royal-400 uppercase tracking-wider mb-2">Platform</p>
            {mainNavItems.map((item) => {
              const isActive = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  className={`block px-3.5 py-2 rounded-xl text-xs font-semibold transition-all truncate ${
                    isActive
                      ? "bg-royal-600 text-white shadow-royal"
                      : "text-slate-300 hover:bg-royal-800 hover:text-white"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </div>

          {/* Navigation Section 2: Workspace Tools */}
          <div className="space-y-1">
            <div className="px-3 flex items-center justify-between mb-2">
              <p className="text-[10px] font-bold text-royal-400 uppercase tracking-wider">Workspace</p>
              {activeProject && (
                <span className="text-[10px] font-bold text-royal-300">
                  {activeProject.paper_count ?? 0}
                </span>
              )}
            </div>
            {projectNavItems.map((item) => {
              const isActive =
                pathname === item.href ||
                (item.href !== "/dashboard" && pathname.startsWith(item.href));
              const showCount = item.label === "Workspace & PDF Upload" && activeProject;
              return (
                <Link
                  key={item.label}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  className={`flex items-center justify-between gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold transition-all ${
                    isActive
                      ? "bg-royal-600 text-white shadow-royal"
                      : "text-slate-300 hover:bg-royal-800 hover:text-white"
                  }`}
                >
                  <span className="truncate">{item.label}</span>
                  {showCount && (
                    <span className="px-1.5 py-0.5 rounded-full bg-royal-900/60 border border-royal-500/30 text-[10px] font-bold text-white shrink-0">
                      {activeProject.paper_count ?? 0}
                    </span>
                  )}
                  {item.label === "Research Chat" && isChatBusy && (
                    <span
                      title="Chat processing in background"
                      className="px-1.5 py-0.5 rounded-full bg-emerald-500/90 text-[9px] font-bold text-white shrink-0 animate-pulse"
                    >
                      {activeChatState?.queue?.length ? `Q:${activeChatState.queue.length}` : "Live"}
                    </span>
                  )}
                </Link>
              );
            })}
          </div>
        </div>
      </div>

      {/* Footer Section: Settings & User Profile */}
      <div className="pt-4 border-t border-royal-800/80 space-y-2 shrink-0">
        <Link
          href="/settings"
          onClick={() => setMobileOpen(false)}
          className={`block px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
            pathname === "/settings" ? "bg-royal-600 text-white" : "text-slate-300 hover:bg-royal-800"
          }`}
        >
          Settings
        </Link>

        <div className="p-3 rounded-xl bg-royal-800/50 border border-royal-700/40 flex items-center justify-between gap-2">
          <div className="text-[11px] min-w-0">
            <p className="font-bold text-white leading-tight truncate">{userName}</p>
            <p className="text-[9px] text-royal-300 truncate">{userRole}</p>
          </div>

          <button
            type="button"
            onClick={handleLogout}
            className="text-[10px] font-semibold text-slate-300 hover:text-white px-2 py-1 rounded bg-royal-900/70 border border-royal-700/50 shrink-0 transition"
          >
            Sign Out
          </button>
        </div>
      </div>
    </>
  );

  return (
    <>
      {/* Desktop Fixed Sidebar */}
      <aside className="hidden md:flex w-64 shrink-0 sticky top-0 h-screen glass-royal-sidebar p-5 flex-col justify-between border-r border-royal-800 shadow-2xl z-30 overflow-hidden">
        {sidebarBody(false)}
      </aside>

      {/* Mobile Slide-Over Sidebar Drawer */}
      {mobileOpen && (
        <div className="md:hidden fixed inset-0 z-50 flex">
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-72 max-w-[85vw] h-full glass-royal-sidebar p-4 flex flex-col justify-between border-r border-royal-800 shadow-2xl overflow-hidden">
            {sidebarBody(true)}
          </aside>
        </div>
      )}
    </>
  );
}
