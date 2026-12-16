import { create } from "zustand";
import { ApiError, apiRequest } from "@/lib/api";
import { Project } from "@/types";

function getTokenScope(): string {
  if (typeof window === "undefined") return "anon";
  const token = localStorage.getItem("token") || "";
  return token ? token.slice(-16) : "anon";
}

function getCacheKey(): string {
  return `researchlens_ws_cache:${getTokenScope()}`;
}

interface CachedWorkspaceSnapshot {
  projects: Project[];
  userName?: string;
  userRole?: string;
}

function loadSnapshot(): CachedWorkspaceSnapshot | null {
  if (typeof window === "undefined") return null;
  const scope = getTokenScope();
  if (scope === "anon") return null;
  try {
    const raw = sessionStorage.getItem(getCacheKey());
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed?.projects)) return null;
    return parsed as CachedWorkspaceSnapshot;
  } catch {
    return null;
  }
}

function saveSnapshot(snapshot: CachedWorkspaceSnapshot) {
  if (typeof window === "undefined") return;
  const scope = getTokenScope();
  if (scope === "anon") return;
  try {
    sessionStorage.setItem(getCacheKey(), JSON.stringify(snapshot));
  } catch {
    // ignore quota errors
  }
}

interface WorkspaceStore {
  projects: Project[];
  activeProjectId: string;
  loadingProjects: boolean;
  hasFetchedOnce: boolean;
  projectsError: boolean;
  userName: string;
  userRole: string;
  _tokenScope: string;
  hydrateFromSession: () => void;
  setActiveProjectId: (id: string) => void;
  fetchProjects: (preferredId?: string, force?: boolean) => Promise<void>;
  fetchCurrentUser: () => Promise<void>;
  prependProject: (project: Project) => void;
  clearStore: () => void;
}

let inFlightProjectsPromise: Promise<void> | null = null;
let inFlightUserPromise: Promise<void> | null = null;

export const useWorkspaceStore = create<WorkspaceStore>((set, get) => ({
  projects: [],
  activeProjectId: "",
  loadingProjects: false,
  hasFetchedOnce: false,
  projectsError: false,
  userName: "Researcher",
  userRole: "Account",
  _tokenScope: "",

  hydrateFromSession: () => {
    const scope = getTokenScope();
    if (get()._tokenScope === scope && get().projects.length > 0) return;

    const snap = loadSnapshot();
    if (snap) {
      set({
        projects: snap.projects,
        userName: snap.userName || "Researcher",
        userRole: snap.userRole || "Account",
        _tokenScope: scope,
      });
    } else if (get()._tokenScope !== scope) {
      set({
        projects: [],
        activeProjectId: "",
        hasFetchedOnce: false,
        userName: "Researcher",
        userRole: "Account",
        _tokenScope: scope,
      });
    }
  },

  setActiveProjectId: (id: string) => {
    set({ activeProjectId: id });
  },

  prependProject: (project: Project) => {
    const next = [project, ...get().projects.filter((p) => p.id !== project.id)];
    set({ projects: next, activeProjectId: project.id, hasFetchedOnce: true });
    saveSnapshot({ projects: next, userName: get().userName, userRole: get().userRole });
  },

  clearStore: () => {
    if (typeof window !== "undefined") {
      try {
        sessionStorage.removeItem(getCacheKey());
      } catch {
        // ignore
      }
    }
    set({
      projects: [],
      activeProjectId: "",
      loadingProjects: false,
      hasFetchedOnce: false,
      projectsError: false,
      userName: "Researcher",
      userRole: "Account",
      _tokenScope: "",
    });
  },

  fetchCurrentUser: async () => {
    get().hydrateFromSession();
    if (inFlightUserPromise) return inFlightUserPromise;

    inFlightUserPromise = (async () => {
      try {
        const me = await apiRequest<{ full_name?: string; username?: string; email?: string; role?: string }>("/auth/me");
        const nextName = me.full_name || me.username || me.email || "Researcher";
        const nextRole = (me.role || "researcher").toUpperCase();
        set({ userName: nextName, userRole: nextRole, _tokenScope: getTokenScope() });
        saveSnapshot({ projects: get().projects, userName: nextName, userRole: nextRole });
      } catch {
        // Keep current fallback if unauthenticated
      } finally {
        inFlightUserPromise = null;
      }
    })();

    return inFlightUserPromise;
  },

  fetchProjects: async (preferredId?: string, force = false) => {
    get().hydrateFromSession();
    if (inFlightProjectsPromise && !force) return inFlightProjectsPromise;

    let run: Promise<void> | null = null;
    run = (async () => {
      set({ loadingProjects: true, projectsError: false });
      try {
        let data: Project[];
        try {
          data = await apiRequest<Project[]>("/projects");
        } catch (err) {
          if (err instanceof ApiError && err.status === 401) {
            throw err;
          }
          await new Promise((r) => setTimeout(r, 500));
          data = await apiRequest<Project[]>("/projects");
        }

        const currentActive = preferredId || get().activeProjectId;
        const resolvedId =
          (currentActive && data.find((p) => p.id === currentActive)?.id) ||
          data[0]?.id ||
          "";

        set({
          projects: data,
          activeProjectId: resolvedId,
          loadingProjects: false,
          hasFetchedOnce: true,
          projectsError: false,
          _tokenScope: getTokenScope(),
        });
        saveSnapshot({
          projects: data,
          userName: get().userName,
          userRole: get().userRole,
        });
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          set({
            projects: [],
            activeProjectId: "",
            loadingProjects: false,
            hasFetchedOnce: true,
            projectsError: false,
          });
        } else {
          set({
            loadingProjects: false,
            hasFetchedOnce: true,
            projectsError: true,
          });
        }
      } finally {
        if (inFlightProjectsPromise === run) {
          inFlightProjectsPromise = null;
        }
      }
    })();

    inFlightProjectsPromise = run;
    return run;
  },
}));
