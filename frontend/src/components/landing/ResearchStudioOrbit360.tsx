"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Pause, Play, RotateCw, ArrowUpRight, Sparkles } from "lucide-react";

interface OrbitModuleCard {
  id: string;
  windowTitle: string;
  tag: string;
  metric: string;
  imageSrc: string;
  accentColor: string;
  borderGlow: string;
  route: string;
  summary: string;
  highlights: string[];
}

const ORBIT_MODULES: OrbitModuleCard[] = [
  {
    id: "gap-radar",
    windowTitle: "ResearchLens — 9-Stage Gap Radar",
    tag: "COUNTER-EVIDENCE",
    metric: "0-100% Novelty",
    imageSrc: "/images/orbit_gap_radar.jpg",
    accentColor: "text-emerald-300",
    borderGlow: "rgba(16, 185, 129, 0.45)",
    route: "/dashboard",
    summary: "Cross-checks candidate limitations across saved workspace PDFs and global scholarly records.",
    highlights: ["9-Stage Verification", "Counter-Evidence Audit", "Cross-Paper Gaps"],
  },
  {
    id: "discovery",
    windowTitle: "ResearchLens — Paper Discovery",
    tag: "250M+ INDEX",
    metric: "OpenAlex + PubMed",
    imageSrc: "/images/dashboard_scholar_studio.png",
    accentColor: "text-sky-300",
    borderGlow: "rgba(56, 189, 248, 0.45)",
    route: "/papers",
    summary: "Search natural-language queries across Semantic Scholar, OpenAlex, PubMed, and Scopus with DOI dedup.",
    highlights: ["Natural Query Count", "DOI Deduplication", "1-Click Workspace Save"],
  },
  {
    id: "rag-chat",
    windowTitle: "ResearchLens — Hybrid RAG Chat",
    tag: "BGE + BM25 + RRF",
    metric: "Zero Hallucination",
    imageSrc: "/images/dashboard_literature_chat.png",
    accentColor: "text-cyan-300",
    borderGlow: "rgba(34, 211, 238, 0.45)",
    route: "/chat",
    summary: "Dense pgvector + Okapi BM25 + Cross-Encoder reranking with multilingual Hinglish/Hindi/English citations.",
    highlights: ["Exact Page Citations", "RRF + Reranker", "Background Queue"],
  },
  {
    id: "knowledge-graph",
    windowTitle: "ResearchLens — Citation Graph",
    tag: "NETWORK TOPOLOGY",
    metric: "Multi-Hop Links",
    imageSrc: "/images/dashboard_knowledge_graph.png",
    accentColor: "text-indigo-300",
    borderGlow: "rgba(129, 140, 248, 0.45)",
    route: "/dashboard",
    summary: "Maps workspace papers, methodologies, datasets, and blindspots into an interactive cluster graph.",
    highlights: ["Paper -> Method Links", "Cluster Centrality", "Gap Isolation"],
  },
  {
    id: "novelty-latex",
    windowTitle: "ResearchLens — Gap & LaTeX Studio",
    tag: "IEEE / OVERLEAF",
    metric: "1-Click Export",
    imageSrc: "/images/dashboard_gap_validator.png",
    accentColor: "text-amber-300",
    borderGlow: "rgba(251, 191, 36, 0.4)",
    route: "/reports",
    summary: "Audits proposed hypothesis originality and exports IEEEtran LaTeX + BibTeX manuscripts.",
    highlights: ["Cosine Prior-Art Check", "IEEEtran LaTeX", "BibTeX Export"],
  },
];

/**
 * 360-degree rotating 3D orbital product showcase inspired by a dark glassmorphism
 * multi-window studio orbiting a glowing AI core hub.
 */
export default function ResearchStudioOrbit360() {
  const stageRef = useRef<HTMLDivElement>(null);
  const [angleDeg, setAngleDeg] = useState<number>(0);
  const [isPlaying, setIsPlaying] = useState<boolean>(true);
  const [isHovered, setIsHovered] = useState<boolean>(false);
  const [activeId, setActiveId] = useState<string>(ORBIT_MODULES[0].id);
  const [stageWidth, setStageWidth] = useState<number>(960);

  const dragStartX = useRef<number | null>(null);
  const dragStartAngle = useRef<number>(0);

  useEffect(() => {
    const updateWidth = () => {
      if (stageRef.current) {
        setStageWidth(stageRef.current.offsetWidth || 960);
      }
    };
    updateWidth();
    window.addEventListener("resize", updateWidth);
    return () => window.removeEventListener("resize", updateWidth);
  }, []);

  // Continuous smooth 360-degree orbital rotation
  useEffect(() => {
    if (!isPlaying || isHovered) return;
    let frameId: number;
    let lastTime = performance.now();

    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - lastTime) / 1000);
      lastTime = now;
      setAngleDeg((prev) => (prev + dt * 16) % 360);
      frameId = requestAnimationFrame(tick);
    };

    frameId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frameId);
  }, [isPlaying, isHovered]);

  const handlePointerDown = (e: React.PointerEvent) => {
    dragStartX.current = e.clientX;
    dragStartAngle.current = angleDeg;
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    if (dragStartX.current === null) return;
    const dx = e.clientX - dragStartX.current;
    setAngleDeg((dragStartAngle.current + dx * 0.35 + 3600) % 360);
  };

  const handlePointerUp = () => {
    dragStartX.current = null;
  };

  const activeModule = ORBIT_MODULES.find((m) => m.id === activeId) || ORBIT_MODULES[0];
  const isCompact = stageWidth < 640;
  const radiusX = isCompact ? Math.max(125, stageWidth * 0.34) : Math.min(410, stageWidth * 0.38);
  const radiusY = isCompact ? 115 : 185;

  return (
    <section
      id="studio-orbit-360"
      className="relative py-16 sm:py-24 px-4 sm:px-6 md:px-12 overflow-hidden bg-transparent text-white"
    >
      <div className="max-w-7xl mx-auto">
        {/* Section Header */}
        <div className="text-center max-w-3xl mx-auto mb-10 sm:mb-12">
          <div className="inline-flex items-center gap-2 px-3.5 py-1 rounded-full bg-sky-500/10 border border-sky-400/35 text-sky-300 text-[11px] font-mono font-bold uppercase tracking-widest mb-4">
            <Sparkles className="w-3.5 h-3.5" />
            360° ResearchLens Studio Ecosystem
          </div>
          <h2 className="text-2xl sm:text-4xl md:text-5xl font-black uppercase tracking-tight text-white mb-3">
            ONE AI CORE. EVERY RESEARCH TOOL IN 360° ORBIT.
          </h2>
          <p className="text-xs sm:text-sm md:text-base text-slate-300 leading-relaxed">
            Watch every module of ResearchLens.ai revolve around our Hybrid RAG &amp; Neon pgvector Core — click or drag any window to inspect live capabilities.
          </p>
        </div>

        {/* 360-Degree Orbital Stage */}
        <div
          ref={stageRef}
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => {
            setIsHovered(false);
            handlePointerUp();
          }}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          className="relative mx-auto h-[540px] sm:h-[650px] md:h-[680px] w-full max-w-6xl select-none cursor-grab active:cursor-grabbing flex items-center justify-center rounded-3xl border border-white/10 bg-black/75 shadow-[0_0_80px_rgba(14,165,233,0.12)] overflow-hidden"
          style={{ perspective: "1400px" }}
        >
          {/* Subtle Orbital Track Rings */}
          <div
            className="pointer-events-none absolute rounded-full border border-sky-400/20"
            style={{
              width: `${radiusX * 2.05}px`,
              height: `${radiusY * 2.05}px`,
              transform: "rotateX(12deg)",
            }}
          />
          <div
            className="pointer-events-none absolute rounded-full border border-dashed border-cyan-300/15 animate-spin"
            style={{
              width: `${radiusX * 1.45}px`,
              height: `${radiusY * 1.5}px`,
              animationDuration: "38s",
            }}
          />

          {/* Central Glowing Cloud Core + Foreground Studio Window (Matches Reference Hero Composition) */}
          <div className="relative z-20 flex flex-col items-center justify-center pointer-events-none -mt-6">
            {/* Glowing Electric-Blue AI Core Hub */}
            <div className="relative w-36 h-36 sm:w-52 sm:h-52 -mb-10 sm:-mb-14 flex items-center justify-center">
              <div
                className="absolute inset-2 rounded-full blur-3xl opacity-75"
                style={{
                  background: "radial-gradient(circle, rgba(56,189,248,0.65) 0%, rgba(14,165,233,0.18) 55%, transparent 75%)",
                }}
              />
              <img
                src="/images/orbit_core_hub.jpg"
                alt="ResearchLens AI Core Cloud Hub"
                className="relative w-full h-full object-contain rounded-full mix-blend-screen drop-shadow-[0_0_35px_rgba(56,189,248,0.75)]"
              />
            </div>

            {/* Foreground Main ResearchLens Studio Window */}
            <div className="w-[210px] sm:w-[275px] rounded-2xl border border-sky-400/40 bg-[#111622]/95 shadow-[0_24px_60px_rgba(0,0,0,0.9),0_0_35px_rgba(56,189,248,0.22)] backdrop-blur-xl overflow-hidden">
              <div className="flex items-center justify-between px-3 py-2 bg-[#171d2b] border-b border-white/10">
                <div className="flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-full bg-rose-500" />
                  <span className="w-2.5 h-2.5 rounded-full bg-amber-400" />
                  <span className="w-2.5 h-2.5 rounded-full bg-emerald-400" />
                </div>
                <span className="text-[10px] sm:text-[11px] font-mono font-bold text-slate-200 tracking-wide">
                  ResearchLens Studio
                </span>
                <span className="text-[9px] font-mono text-sky-400 font-bold">
                  {Math.round(angleDeg)}°
                </span>
              </div>
              <div className="relative aspect-[16/10] w-full bg-[#0b0f17]">
                <img
                  src="/images/orbit_studio_main.jpg"
                  alt="ResearchLens Studio 3D Workspace"
                  className="w-full h-full object-cover"
                />
                <div className="absolute inset-x-0 bottom-0 p-2.5 bg-gradient-to-t from-black/90 via-black/50 to-transparent flex items-center justify-between">
                  <span className="text-[10px] font-mono font-bold text-sky-300 uppercase">
                    BGE-384 + BM25 + 9-Stage Gaps
                  </span>
                  <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
                </div>
              </div>
            </div>
          </div>

          {/* 5 Floating App Windows Orbiting 360 Degrees Around the Core */}
          {ORBIT_MODULES.map((mod, idx) => {
            const theta = ((angleDeg + idx * (360 / ORBIT_MODULES.length)) * Math.PI) / 180;
            const x = Math.sin(theta) * radiusX;
            const y = -Math.cos(theta) * radiusY - 12;
            const depth = (Math.cos(theta) + 1) / 2; // 0 (back) -> 1 (front)
            // Keep orbiting windows away from covering the center badge too aggressively while showing true 3D depth
            const scale = isCompact ? 0.62 + depth * 0.24 : 0.72 + depth * 0.30;
            const opacity = 0.48 + depth * 0.52;
            const zIndex = cosDepthZIndex(theta);
            const rotateY = -Math.sin(theta) * 18;
            const isSelected = activeId === mod.id;

            return (
              <button
                key={mod.id}
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setActiveId(mod.id);
                }}
                aria-label={mod.windowTitle}
                className="absolute left-1/2 top-1/2 text-left transition-shadow duration-200 focus:outline-none group"
                style={{
                  zIndex,
                  opacity,
                  transform: `translate(-50%, -50%) translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0px) scale(${scale.toFixed(3)}) rotateY(${rotateY.toFixed(1)}deg)`,
                }}
              >
                <div
                  className={`w-[185px] sm:w-[245px] rounded-xl overflow-hidden bg-[#131823]/95 backdrop-blur-md border transition-colors ${
                    isSelected ? "border-sky-400" : "border-white/15 group-hover:border-sky-300/60"
                  }`}
                  style={{
                    boxShadow: isSelected
                      ? `0 18px 40px rgba(0,0,0,0.85), 0 0 28px ${mod.borderGlow}`
                      : "0 14px 32px rgba(0,0,0,0.75)",
                  }}
                >
                  {/* macOS Window Title Bar */}
                  <div className="flex items-center justify-between px-2.5 py-1.5 bg-[#1b2230] border-b border-white/10">
                    <div className="flex items-center gap-1">
                      <span className="w-2 h-2 rounded-full bg-rose-500/90" />
                      <span className="w-2 h-2 rounded-full bg-amber-400/90" />
                      <span className="w-2 h-2 rounded-full bg-emerald-400/90" />
                    </div>
                    <span className="text-[9px] sm:text-[10px] font-mono text-slate-200 font-semibold truncate max-w-[130px] sm:max-w-[165px]">
                      {mod.windowTitle.replace("ResearchLens — ", "")}
                    </span>
                  </div>

                  {/* Generated / App Screenshot Preview */}
                  <div className="relative aspect-[16/10] w-full bg-[#090d14] overflow-hidden">
                    <img
                      src={mod.imageSrc}
                      alt={mod.windowTitle}
                      className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500"
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-transparent to-transparent" />
                    <div className="absolute bottom-1.5 left-2 right-2 flex items-center justify-between gap-1">
                      <span className={`text-[9px] font-mono font-extrabold uppercase ${mod.accentColor}`}>
                        {mod.tag}
                      </span>
                      <span className="text-[9px] font-mono text-white/90 bg-black/70 px-1.5 py-0.5 rounded border border-white/15">
                        {mod.metric}
                      </span>
                    </div>
                  </div>
                </div>
              </button>
            );
          })}

          {/* Orbit Controls Bar */}
          <div className="absolute bottom-3 left-1/2 -translate-x-1/2 z-40 flex items-center gap-2 px-3 py-1.5 rounded-full bg-black/80 border border-white/15 backdrop-blur-md">
            <button
              type="button"
              onClick={() => setIsPlaying((p) => !p)}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/10 hover:bg-white/20 text-[10px] font-mono font-bold text-white transition"
            >
              {isPlaying ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3" />}
              {isPlaying ? "Pause 360°" : "Rotate 360°"}
            </button>
            <button
              type="button"
              onClick={() => setAngleDeg((prev) => (prev + 72) % 360)}
              className="flex items-center gap-1 px-2.5 py-1 rounded-full bg-sky-500/20 hover:bg-sky-500/35 text-[10px] font-mono font-bold text-sky-200 transition"
            >
              <RotateCw className="w-3 h-3" />
              Step 72°
            </button>
            <span className="hidden sm:inline text-[10px] font-mono text-slate-400 pr-1">
              Drag horizontally to spin
            </span>
          </div>
        </div>

        {/* Active Orbiting Module Inspector Strip */}
        <div className="mt-6 max-w-5xl mx-auto rounded-2xl border border-white/15 bg-white/[0.03] backdrop-blur-md p-4 sm:p-5 flex flex-col md:flex-row items-start md:items-center justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`text-[10px] font-mono font-extrabold uppercase px-2 py-0.5 rounded bg-white/10 ${activeModule.accentColor}`}>
                {activeModule.tag}
              </span>
              <h3 className="text-sm sm:text-base font-extrabold text-white">
                {activeModule.windowTitle}
              </h3>
            </div>
            <p className="text-xs sm:text-sm text-slate-300 leading-relaxed">
              {activeModule.summary}
            </p>
            <div className="flex flex-wrap gap-2 pt-1">
              {activeModule.highlights.map((item) => (
                <span
                  key={item}
                  className="text-[10px] font-mono text-slate-200 px-2 py-0.5 rounded-md bg-white/5 border border-white/10"
                >
                  {item}
                </span>
              ))}
            </div>
          </div>

          <Link
            href={activeModule.route}
            className="shrink-0 inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-white text-black hover:bg-slate-200 font-extrabold text-xs uppercase tracking-wider transition"
          >
            Open Module
            <ArrowUpRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      </div>
    </section>
  );
}

function cosDepthZIndex(theta: number): number {
  const depth = Math.cos(theta);
  // Put front-arc cards above the center core (20) and back-arc cards behind the center core (20)
  return depth >= 0 ? Math.round(25 + depth * 10) : Math.round(10 + (depth + 1) * 8);
}
