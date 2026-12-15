"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { apiRequest } from "@/lib/api";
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
  const [userName, setUserName] = useState<string>("Researcher");
  const [userRole, setUserRole] = useState<string>("Account");

  useEffect(() => {
    if (typeof window !== "undefined") {
      try {
        const storedUser = localStorage.getItem("user");
        if (storedUser) {
          const parsed = JSON.parse(storedUser);
          setUserName(parsed.full_name || parsed.username || parsed.email || "Researcher");
          setUserRole((parsed.role || "researcher").toUpperCase());
        }
      } catch {
        // ignore storage parse issues
      }
    }
    fetchProjects();
  }, [projectId]);

  const fetchProjects = async () => {
    try {
      const data = await apiRequest<Project[]>("/projects");
      setProjects(data);
      if (projectId) {
        const found = data.find((p) => p.id === projectId);
        if (found) setActiveProject(found);
      } else if (data.length > 0) {
        setActiveProject(data[0]);
      } else {
        setActiveProject(null);
      }
    } catch {
      setProjects([]);
      setActiveProject(null);
    }
  };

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
    { label: "Scholar Studio (Search & Embed)", href: "/scholar-studio" },
    { label: "Global Paper Discovery", href: "/papers" },
    { label: "Thesis Novelty Checker", href: "/novelty-checker" },
    { label: "Working Architecture", href: "/working-architecture" },
    { label: "Compare Papers", href: "/compare" },
    { label: "Literature Reports", href: "/reports" },
  ];

  const projectNavItems = [
    {
      label: "Workspace & PDF Upload",
      href: currentProjId ? `/workspace/${currentProjId}` : "/workspace",
    },
    {
      label: "RAG Research Chat",
      href: currentProjId ? `/chat/${currentProjId}` : "/chat",
    },
    {
      label: "Research Gap Finder",
      href: currentProjId ? `/research-gaps/${currentProjId}` : "/dashboard",
    },
    {
      label: "Novelty Checker (0-100%)",
      href: currentProjId ? `/novelty-checker/${currentProjId}` : "/novelty-checker",
    },
    {
      label: "Knowledge Graph",
      href: currentProjId ? `/trends/${currentProjId}` : "/dashboard",
    },
  ];

  return (
    <aside className="w-64 shrink-0 sticky top-0 h-screen glass-royal-sidebar p-5 flex flex-col justify-between border-r border-royal-800 shadow-2xl z-30 overflow-hidden">
      <div className="flex flex-col min-h-0 flex-1 overflow-hidden">
        {/* Brand Header */}
        <Link href="/dashboard" className="block mb-5 px-2 shrink-0">
          <h1 className="font-extrabold text-white text-lg leading-tight tracking-tight">ResearchLens.ai</h1>
          <p className="text-[11px] text-royal-400 font-semibold uppercase tracking-wider">AI Research Platform</p>
        </Link>

        {/* Active Project Switcher Dropdown */}
        <div className="relative mb-5 shrink-0">
          <label className="px-2 text-[10px] font-bold text-royal-400 uppercase tracking-wider block mb-1.5">
            Active Workspace
          </label>
          
          <button
            onClick={() => setShowProjectDropdown(!showProjectDropdown)}
            className="w-full px-3 py-2.5 rounded-xl bg-royal-800/80 hover:bg-royal-800 text-left border border-royal-700/60 flex items-center justify-between text-xs text-white transition shadow-sm"
          >
            <div className="truncate pr-2">
              <p className="font-bold text-white truncate">{activeProject?.title || "No Active Project"}</p>
              <p className="text-[10px] text-royal-300 truncate">{activeProject?.research_topic || "Select or create project"}</p>
            </div>
            <span className="text-[10px] text-royal-300 flex-shrink-0">{showProjectDropdown ? "▲" : "▼"}</span>
          </button>

          {showProjectDropdown && (
            <div className="absolute top-full left-0 right-0 mt-2 bg-royal-900 border border-royal-700 rounded-xl shadow-2xl p-2 z-50 space-y-1 max-h-60 overflow-y-auto">
              {projects.length === 0 ? (
                <Link
                  href="/dashboard"
                  onClick={() => setShowProjectDropdown(false)}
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
                      router.push(`/workspace/${p.id}`);
                    }}
                    className={`w-full text-left px-3 py-2 rounded-lg text-xs transition ${
                      p.id === currentProjId ? "bg-royal-600 text-white font-bold" : "text-slate-300 hover:bg-royal-800"
                    }`}
                  >
                    <p className="truncate font-semibold">{p.title}</p>
                    <p className="text-[10px] opacity-75 truncate">{p.research_topic}</p>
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

          {/* Navigation Section 2: Workspace & RAG Tools */}
          <div className="space-y-1">
            <p className="px-3 text-[10px] font-bold text-royal-400 uppercase tracking-wider mb-2">Workspace & RAG</p>
            {projectNavItems.map((item) => {
              const isActive =
                pathname === item.href ||
                (item.href !== "/dashboard" && pathname.startsWith(item.href));
              return (
                <Link
                  key={item.label}
                  href={item.href}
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
        </div>
      </div>

      {/* Footer Section: Settings & User Profile */}
      <div className="pt-4 border-t border-royal-800/80 space-y-2 shrink-0">
        <Link
          href="/settings"
          className={`block px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
            pathname === "/settings" ? "bg-royal-600 text-white" : "text-slate-300 hover:bg-royal-800"
          }`}
        >
          Settings & RAG Config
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
    </aside>
  );
}
