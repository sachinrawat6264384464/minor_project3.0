"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { 
  Sparkles, 
  ArrowRight, 
  X, 
  Cpu, 
  Layers,
  ChevronLeft,
  ChevronRight,
  Play,
  Pause,
  MoveHorizontal,
  ExternalLink,
  RotateCw,
  Search,
  CheckCircle2
} from "lucide-react";
import Link from "next/link";

export interface AcademicDoc {
  id: string;
  title: string;
  shortTitle: string;
  venue: string;
  year: number;
  doi: string;
  category: string;
  pageCount: number;
  techStack: string;
  pipelineRole: string;
  specHeader: string;
  specDetails: string;
  keyMetric: string;
  nearestVectorSim: number;
  sections: {
    abstract: string;
    methods: string;
    limitations: string;
    keyMetric: string;
  };
  chunkSnippet: string;
}

const ACADEMIC_DOCS: AcademicDoc[] = [
  {
    id: "tech-1",
    title: "Dual-Strategy Literature Search & Contextual Synthesis",
    shortTitle: "Precision Literature Search",
    venue: "Search Intelligence",
    year: 2025,
    doi: "CAPABILITY.SEARCH.01",
    category: "Deep Search",
    pageCount: 384,
    techStack: "Conceptual Matching • Exact Terminology • Citation Binding",
    pipelineRole: "Conceptual Similarity + Exact Keyword Matching",
    specHeader: "Unified Literature Retrieval:",
    specDetails: "Combines conceptual understanding with exact scientific term matching to surface relevant equations, theorems, datasets, and terminology without losing context.",
    keyMetric: "Verified Page-Level Citations",
    nearestVectorSim: 0.942,
    sections: {
      abstract: "Solves keyword mismatch and missed conceptual connections across academic literature by uniting meaning-based discovery with exact scientific terminology matching.",
      methods: "Evaluates your question across both conceptual meaning and exact scientific phrases simultaneously, ranking the strongest evidence passages at the top.",
      limitations: "Requires uploaded or saved PDFs with extractable academic text.",
      keyMetric: "Strict source-grounded answers tied directly to indexed pages"
    },
    chunkSnippet: "Evidence Spotlight: 'Combining semantic understanding with exact technical term matching prevents missed theorems, formulas, and specialized terminology.'"
  },
  {
    id: "tech-2",
    title: "Multi-Pass Passage Relevance Scoring & Filtering",
    shortTitle: "Passage Relevance Scoring",
    venue: "Precision Filtering",
    year: 2025,
    doi: "CAPABILITY.FILTER.02",
    category: "Evidence Selection",
    pageCount: 512,
    techStack: "Deep Context Filtering • Citation Verification",
    pipelineRole: "Candidate Screening & Context Selection",
    specHeader: "High-Precision Passage Screening:",
    specDetails: "Screens candidate excerpts across your workspace papers to remove off-topic matches before generating grounded research responses.",
    keyMetric: "Reduced False-Positive Matches",
    nearestVectorSim: 0.918,
    sections: {
      abstract: "Filters out surface-level keyword overlaps so only genuinely relevant methodology, baseline, and limitation passages enter the answer synthesis stage.",
      methods: "Top candidate passages are scored against your research question so the highest-supporting sections are prioritized with page provenance.",
      limitations: "Focused on top-ranked passages per query turn for responsive answers.",
      keyMetric: "Prioritizes directly verifiable excerpts over generic summaries"
    },
    chunkSnippet: "Evidence Screening: 'Precision filtering ensures extracted claims directly substantiate research questions rather than merely sharing surface vocabulary.'"
  },
  {
    id: "tech-3",
    title: "Structured Research Gap & Limitation Analysis",
    shortTitle: "Research Gap Discovery",
    venue: "Gap Intelligence",
    year: 2025,
    doi: "CAPABILITY.GAPS.03",
    category: "Research Gap Engine",
    pageCount: 9,
    techStack: "Limitation Taxonomy • Cross-Paper Gap Detection",
    pipelineRole: "Limitation Categorization & Experiment Ideas",
    specHeader: "Structured Gap & Novelty Workflow:",
    specDetails: "Isolates paper Limitations & Future Work sections, categorizes bottlenecks clearly, and helps validate proposed research directions.",
    keyMetric: "Structured 9-Dimension Extraction",
    nearestVectorSim: 0.895,
    sections: {
      abstract: "Streamlines end-to-end research gap discovery through section-aware limitation extraction, structured taxonomy grouping, and evidence-backed validation.",
      methods: "Extracts Research Objective, Problem Statement, Methodology, Models, Datasets, Metrics, Results, Limitations, and Future Work with page citations.",
      limitations: "Requires user review for domain-specific experimental protocols before lab execution.",
      keyMetric: "9 structured academic dimensions extracted per indexed paper"
    },
    chunkSnippet: "Gap Analysis: 'Every extracted limitation and future direction remains linked to the original PDF section and exact page excerpt.'"
  },
  {
    id: "tech-4",
    title: "Isolated Project Workspaces & Multi-Paper Library",
    shortTitle: "Isolated Project Workspaces",
    venue: "Workspace Organization",
    year: 2025,
    doi: "CAPABILITY.WORKSPACE.04",
    category: "Research Library",
    pageCount: 13,
    techStack: "Per-Project Indexing • Private Scholar Workspaces",
    pipelineRole: "Fast Project-Isolated Literature Indexing",
    specHeader: "Project-Scoped Literature Storage:",
    specDetails: "Keeps every thesis, survey, or lab topic inside its own isolated workspace so papers, chats, knowledge graphs, and reports never mix.",
    keyMetric: "Strict Per-Project Data Isolation",
    nearestVectorSim: 0.867,
    sections: {
      abstract: "Organizes your research papers, extracted insights, knowledge graphs, and conversation history inside dedicated, account-isolated project workspaces.",
      methods: "Each workspace maintains separate literature collections, extracted structured analyses, and grounded chat memory.",
      limitations: "Workspace access is restricted exclusively to the authenticated project owner.",
      keyMetric: "Zero cross-project leakage across private scholar workspaces"
    },
    chunkSnippet: "Workspace Organization: 'Partitioning papers and insights by project ensures your thesis citations stay strictly scoped to the active study.'"
  },
  {
    id: "tech-5",
    title: "Section-Aware PDF Parsing & Page Provenance",
    shortTitle: "Section-Aware PDF Parsing",
    venue: "Document Intelligence",
    year: 2025,
    doi: "CAPABILITY.PARSER.05",
    category: "PDF Ingestion",
    pageCount: 500,
    techStack: "Layout Detection • Section Mapping • Duplicate Checks",
    pipelineRole: "Structured Section Boundaries & Page Tracking",
    specHeader: "Academic Section Boundary Detection:",
    specDetails: "Parses academic PDFs into Abstract, Methodology, Results, Limitations, and Future Work while preserving exact 1-indexed page numbers.",
    keyMetric: "100% Page-Number Attribution",
    nearestVectorSim: 0.854,
    sections: {
      abstract: "Processes multi-column scientific PDFs while preserving academic headings, paragraph context, and exact page metadata for downstream citation cards.",
      methods: "Combines layout heuristics with normalized academic heading recognition and file-hash deduplication to prevent duplicate uploads.",
      limitations: "Text-selectable PDFs work best; scanned image-only PDFs may have reduced text coverage.",
      keyMetric: "Preserves original heading, normalized section, and page number"
    },
    chunkSnippet: "Document Parsing: 'Every indexed passage retains its source page number and section category, enabling transparent citation verification.'"
  },
  {
    id: "tech-6",
    title: "Global Academic Literature Discovery & One-Click Save",
    shortTitle: "Global Literature Discovery",
    venue: "Paper Discovery",
    year: 2025,
    doi: "CAPABILITY.DISCOVERY.06",
    category: "Literature Discovery",
    pageCount: 200,
    techStack: "Multi-Source Scholar Search • Direct Workspace Save",
    pipelineRole: "Millions of Scholarly Papers Ready to Index",
    specHeader: "Unified Academic Paper Discovery:",
    specDetails: "Search scholarly publications by keyword, year, or topic, review citation counts and abstracts, and save selected papers directly into your active workspace.",
    keyMetric: "Instant Search-to-Workspace Indexing",
    nearestVectorSim: 0.841,
    sections: {
      abstract: "Brings scholarly paper discovery directly into your research workflow with clean filtering, open-access PDF detection, and one-click workspace saving.",
      methods: "Searches major academic indexes, deduplicates titles, highlights open-access PDFs, and saves chosen papers straight to your target workspace.",
      limitations: "Paywalled articles without open-access links can still be uploaded manually as local PDFs.",
      keyMetric: "Seamless discovery-to-analysis pipeline inside one workspace"
    },
    chunkSnippet: "Paper Discovery: 'Search relevant papers, select the exact ones you want, and index them directly into your chosen project workspace.'"
  }
];

export default function CylinderOrbitalShowcase3D() {
  const [selectedDocForModal, setSelectedDocForModal] = useState<AcademicDoc | null>(null);
  const [isPaused, setIsPaused] = useState(false);
  const [activeCardIndex, setActiveCardIndex] = useState(0);
  const [hoveredDocId, setHoveredDocId] = useState<string | null>(null);

  // References for ultra-smooth 60/120fps hardware-accelerated RAF animation
  const containerRef = useRef<HTMLDivElement>(null);
  const cylinderRef = useRef<HTMLDivElement>(null);

  const rotationAngleRef = useRef(0);
  const targetAngleRef = useRef(0);
  const tiltXRef = useRef(0);
  const targetTiltXRef = useRef(0);
  const tiltYRef = useRef(-8);
  const targetTiltYRef = useRef(-8);

  const isDraggingRef = useRef(false);
  const isHoveredRef = useRef(false);
  const isPausedRef = useRef(false);
  const startXRef = useRef(0);
  const lastXRef = useRef(0);
  const dragDistanceRef = useRef(0);
  const velocityXRef = useRef(0);
  const lastActiveIndexRef = useRef(0);

  const count = ACADEMIC_DOCS.length;
  const stepAngle = 360 / count; // 60 deg

  // Continuous buttery RAF loop (no CSS transition conflicts, zero jitter)
  useEffect(() => {
    let animId: number;
    let lastTime = performance.now();

    const loop = (now: number) => {
      const dt = Math.min((now - lastTime) / 1000, 0.1);
      lastTime = now;

      if (!isDraggingRef.current) {
        // Handle friction momentum if released with drag velocity
        if (Math.abs(velocityXRef.current) > 0.05) {
          targetAngleRef.current += velocityXRef.current;
          velocityXRef.current *= 0.92; // smooth damping
        } else if (!isPausedRef.current && !isHoveredRef.current) {
          // Slow, continuous majestic auto-orbit (~11 deg/sec)
          targetAngleRef.current += 11 * dt;
        }
      }

      // Smooth lerp (Exponential smoothing eliminates all micro-stutters)
      const diff = targetAngleRef.current - rotationAngleRef.current;
      rotationAngleRef.current += diff * 0.12;

      // Smooth tilt lerp
      tiltXRef.current += (targetTiltXRef.current - tiltXRef.current) * 0.08;
      tiltYRef.current += (targetTiltYRef.current - tiltYRef.current) * 0.08;

      if (cylinderRef.current) {
        cylinderRef.current.style.transform = `rotateX(${tiltYRef.current.toFixed(2)}deg) rotateY(${(rotationAngleRef.current + tiltXRef.current).toFixed(2)}deg)`;
      }

      // Compute active front-facing card index
      const normalizedAngle = ((-rotationAngleRef.current % 360) + 360) % 360;
      const frontIndex = Math.round(normalizedAngle / stepAngle) % count;
      if (frontIndex !== lastActiveIndexRef.current) {
        lastActiveIndexRef.current = frontIndex;
        setActiveCardIndex(frontIndex);
      }

      animId = requestAnimationFrame(loop);
    };

    animId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(animId);
  }, [count, stepAngle]);

  // Sync pause state ref
  useEffect(() => {
    isPausedRef.current = isPaused;
  }, [isPaused]);

  // Drag interaction handlers
  const handlePointerDown = (e: React.PointerEvent) => {
    isDraggingRef.current = true;
    startXRef.current = e.clientX;
    lastXRef.current = e.clientX;
    dragDistanceRef.current = 0;
    velocityXRef.current = 0;
    try {
      (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
    } catch {
      // Ignore if pointer capture fails
    }
  };

  const handlePointerMove = (e: React.PointerEvent) => {
    if (containerRef.current) {
      const rect = containerRef.current.getBoundingClientRect();
      const localX = e.clientX - rect.left;
      const localY = e.clientY - rect.top;
      const normX = Math.max(-1, Math.min(1, (localX / rect.width - 0.5) * 2));
      const normY = Math.max(-1, Math.min(1, (localY / rect.height - 0.5) * 2));

      // Subtle, damped tilt limits (prevent excessive distortion)
      targetTiltXRef.current = normX * 6;
      targetTiltYRef.current = -8 + normY * -5;
    }

    if (isDraggingRef.current) {
      const deltaX = e.clientX - lastXRef.current;
      lastXRef.current = e.clientX;
      dragDistanceRef.current += Math.abs(deltaX);

      // Sensitivity calibrated for natural finger / mouse drag
      targetAngleRef.current += deltaX * 0.45;
      velocityXRef.current = deltaX * 0.45;
    }
  };

  const handlePointerUp = () => {
    isDraggingRef.current = false;
  };

  const handlePointerLeave = () => {
    isDraggingRef.current = false;
    isHoveredRef.current = false;
    targetTiltXRef.current = 0;
    targetTiltYRef.current = -8;
  };

  // Step rotation controls
  const rotatePrev = useCallback(() => {
    velocityXRef.current = 0;
    // Snap cleanly to previous card
    targetAngleRef.current += stepAngle;
  }, [stepAngle]);

  const rotateNext = useCallback(() => {
    velocityXRef.current = 0;
    // Snap cleanly to next card
    targetAngleRef.current -= stepAngle;
  }, [stepAngle]);

  const rotateToIndex = (targetIdx: number) => {
    velocityXRef.current = 0;
    const current = lastActiveIndexRef.current;
    let diff = targetIdx - current;
    if (diff > count / 2) diff -= count;
    if (diff < -count / 2) diff += count;
    targetAngleRef.current -= diff * stepAngle;
  };

  // Responsive dynamic cylinder dimensions
  const [dimensions, setDimensions] = useState({
    radius: 320,
    cardWidth: 260,
    cardHeight: 350,
    stageHeight: 470,
    perspective: 900
  });

  useEffect(() => {
    const updateDimensions = () => {
      const w = window.innerWidth;
      if (w < 400) {
        setDimensions({
          radius: 135,
          cardWidth: 155,
          cardHeight: 235,
          stageHeight: 295,
          perspective: 600
        });
      } else if (w < 480) {
        setDimensions({
          radius: 155,
          cardWidth: 165,
          cardHeight: 245,
          stageHeight: 310,
          perspective: 600
        });
      } else if (w < 768) {
        setDimensions({
          radius: 235,
          cardWidth: 215,
          cardHeight: 305,
          stageHeight: 410,
          perspective: 750
        });
      } else if (w < 1200) {
        setDimensions({
          radius: 285,
          cardWidth: 240,
          cardHeight: 330,
          stageHeight: 450,
          perspective: 850
        });
      } else {
        setDimensions({
          radius: 325,
          cardWidth: 260,
          cardHeight: 350,
          stageHeight: 475,
          perspective: 950
        });
      }
    };

    updateDimensions();
    window.addEventListener("resize", updateDimensions);
    return () => window.removeEventListener("resize", updateDimensions);
  }, []);

  const { radius, cardWidth, cardHeight, stageHeight, perspective } = dimensions;

  return (
    <div 
      ref={containerRef}
      className="relative w-full py-12 sm:py-24 px-4 sm:px-6 lg:px-8 bg-transparent overflow-hidden select-none"
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerLeave={handlePointerLeave}
    >
      {/* 3D Perspective Grid Floor on bottom with generous depth */}
      <div className="absolute inset-x-0 bottom-0 h-[480px] perspective-grid-floor opacity-40 pointer-events-none z-0" />

      {/* =========================================================================
       * SECTION HEADER: BOLD, PREMIUM, HIGH-CONTRAST (Matching User Request)
       * ========================================================================= */}
      <div className="relative z-20 max-w-5xl mx-auto text-center mb-8 sm:mb-12">
        <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white text-black text-[11px] font-mono font-black uppercase tracking-widest mb-4 shadow-[0_0_25px_rgba(255,255,255,0.7)]">
          <Sparkles className="w-3.5 h-3.5 fill-black" />
          360° SPATIAL PIPELINE // ARCHITECTURAL ENGINES
        </div>

        <h2 className="text-2xl sm:text-5xl md:text-6xl font-black uppercase tracking-tight text-white font-sans leading-tight">
          CORE AI & RETRIEVAL <span className="underline decoration-white decoration-2 sm:decoration-6 underline-offset-4 sm:underline-offset-8">PIPELINE ENGINES</span>
        </h2>

        <p className="text-neutral-400 text-xs sm:text-sm md:text-base mt-4 max-w-2xl mx-auto leading-relaxed">
          Interactive 360° cylindrical architecture stage showcasing the 6 specialized AI & retrieval engines powering ResearchLens.ai. Drag left or right to orbit, hover to pause, or click any module for full specifications.
        </p>

        {/* Quick Navigation Control Bar */}
        <div className="mt-6 flex flex-wrap items-center justify-center gap-3 text-xs font-mono">
          <button
            onClick={rotatePrev}
            className="px-3.5 py-1.5 rounded-full bg-white/10 hover:bg-white hover:text-black text-white border border-white/20 transition-all flex items-center gap-1.5 font-bold shadow-[0_0_15px_rgba(255,255,255,0.1)]"
            title="Rotate Left"
          >
            <ChevronLeft className="w-4 h-4" /> PREV ENGINE
          </button>

          <button
            onClick={() => setIsPaused(!isPaused)}
            className={`px-3.5 py-1.5 rounded-full border transition-all flex items-center gap-1.5 font-bold ${
              isPaused 
                ? "bg-white text-black border-white shadow-[0_0_20px_rgba(255,255,255,0.5)]" 
                : "bg-white/10 hover:bg-white/20 text-white border-white/20"
            }`}
            title="Toggle Continuous Orbit"
          >
            {isPaused ? <Play className="w-3.5 h-3.5 fill-current" /> : <Pause className="w-3.5 h-3.5 fill-current" />}
            {isPaused ? "RESUME ORBIT" : "PAUSE ORBIT"}
          </button>

          <button
            onClick={rotateNext}
            className="px-3.5 py-1.5 rounded-full bg-white/10 hover:bg-white hover:text-black text-white border border-white/20 transition-all flex items-center gap-1.5 font-bold shadow-[0_0_15px_rgba(255,255,255,0.1)]"
            title="Rotate Right"
          >
            NEXT ENGINE <ChevronRight className="w-4 h-4" />
          </button>

          {/* Active Module Indicator Badge */}
          <div className="hidden md:inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-black/60 border border-white/20 text-neutral-300 text-[11px]">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span>MODULE {activeCardIndex + 1}/06:</span>
            <span className="font-bold text-white uppercase">{ACADEMIC_DOCS[activeCardIndex]?.category}</span>
          </div>
        </div>
      </div>

      {/* =========================================================================
       * 3D CYLINDRICAL ORBIT STAGE (Responsive & Compact Dimensions)
       * ========================================================================= */}
      <div 
        className="relative w-full flex items-center justify-center cursor-grab active:cursor-grabbing perspective-stage z-10 touch-none overflow-hidden"
        style={{ height: `${stageHeight}px`, perspective: `${perspective}px` }}
        onPointerDown={handlePointerDown}
        onMouseEnter={() => {
          isHoveredRef.current = true;
        }}
        onMouseLeave={() => {
          isHoveredRef.current = false;
          setHoveredDocId(null);
        }}
      >
        {/* The 3D Rotating Cylinder (Updated directly by RAF for 60/120fps fluid GPU motion) */}
        <div 
          ref={cylinderRef}
          className="relative preserve-3d will-change-transform"
          style={{ width: `${cardWidth}px`, height: `${cardHeight}px` }}
        >
          {ACADEMIC_DOCS.map((doc, index) => {
            const angle = stepAngle * index;
            const isHovered = hoveredDocId === doc.id;
            const isFrontCard = activeCardIndex === index;

            return (
              <div
                key={doc.id}
                onMouseEnter={() => {
                  setHoveredDocId(doc.id);
                }}
                onMouseLeave={() => {
                  setHoveredDocId(null);
                }}
                onClick={(e) => {
                  e.stopPropagation();
                  // Only open if it was a click, not a significant drag gesture
                  if (dragDistanceRef.current > 6) return;
                  setSelectedDocForModal(doc);
                }}
                className={`absolute inset-0 rounded-xl transition-opacity duration-300 preserve-3d ${
                  isFrontCard ? "opacity-100 z-30" : isHovered ? "opacity-95 z-20" : "opacity-45 hover:opacity-85 z-10"
                }`}
                style={{
                  width: `${cardWidth}px`,
                  height: `${cardHeight}px`,
                  transform: `rotateY(${angle}deg) translateZ(${radius}px)`,
                  backfaceVisibility: "visible",
                }}
              >
                {/* Advanced Technology Architecture Card */}
                <div 
                  className={`relative w-full h-full p-3.5 sm:p-4 rounded-xl bg-black/95 backdrop-blur-xl border transition-all duration-200 flex flex-col justify-between cursor-pointer ${
                    isHovered || isFrontCard
                      ? "border-white shadow-[0_0_30px_rgba(255,255,255,0.45)] ring-1 ring-white/60 scale-[1.02]" 
                      : "border-white/20 hover:border-white/50 shadow-[0_0_15px_rgba(255,255,255,0.06)]"
                  }`}
                >
                  {/* Subtle Top Glowing Line */}
                  <div className={`absolute top-0 inset-x-4 h-[2px] rounded-full transition-opacity duration-300 ${isFrontCard || isHovered ? "bg-white opacity-100 shadow-[0_0_10px_#fff]" : "bg-white/20 opacity-30"}`} />

                  {/* Top Technology Header */}
                  <div>
                    <div className="flex items-center justify-between border-b border-white/15 pb-2 mb-2">
                      <div className="flex items-center gap-1.5">
                        <Cpu className="w-3 h-3 text-white" />
                        <span className="text-[10px] font-mono font-bold uppercase tracking-wider text-white">
                          {doc.category}
                        </span>
                      </div>
                      <span className="text-[9px] font-mono text-white/90 bg-white/10 px-1.5 py-0.5 rounded border border-white/20 font-semibold">
                        {doc.venue}
                      </span>
                    </div>

                    {/* Technology Title */}
                    <div className="h-0.5 bg-white w-1/2 mb-1.5 rounded-full" />
                    <h3 className="text-xs sm:text-sm font-extrabold text-white font-sans leading-snug line-clamp-2 mb-1">
                      {doc.shortTitle}
                    </h3>

                    {/* Integrated Tech Stack Badge */}
                    <div className="text-[9px] font-mono text-neutral-400 mb-2 truncate">
                      {doc.techStack}
                    </div>

                    {/* Dynamic Spec Header & Description */}
                    <div className="p-2 sm:p-2.5 bg-white/[0.04] border border-white/15 rounded text-[10px] sm:text-[11px] font-sans text-neutral-200 line-clamp-3 sm:line-clamp-4 leading-relaxed">
                      <span className="text-white font-bold block mb-0.5 text-[9px] sm:text-[10px] uppercase tracking-wider font-mono">
                        {doc.specHeader}
                      </span>
                      {doc.specDetails}
                    </div>
                  </div>

                  {/* Bottom Benchmark & Latency Score */}
                  <div className="pt-2 border-t border-white/15">
                    <div className="flex items-center justify-between text-[10px] font-mono">
                      <span className="text-neutral-300 text-[9px] truncate max-w-[140px] font-medium">
                        {doc.keyMetric}
                      </span>
                      <span className="px-1.5 py-0.5 bg-white text-black font-extrabold rounded text-[9px] shadow-[0_0_8px_rgba(255,255,255,0.6)]">
                        SIM {doc.nearestVectorSim}
                      </span>
                    </div>

                    <div className="mt-1.5 text-[8px] sm:text-[9px] font-mono text-neutral-400 flex items-center justify-between">
                      <span className="uppercase tracking-widest text-neutral-400">STAGE 0{index + 1}</span>
                      <span className="text-white hover:underline flex items-center gap-1 font-semibold">
                        View Spec <ArrowRight className="w-2 h-2" />
                      </span>
                    </div>
                  </div>

                  {/* Corner Diamond Highlight on Hover */}
                  {(isHovered || isFrontCard) && (
                    <div className="absolute -top-1.5 -right-1.5 w-3.5 h-3.5 bg-white rounded-full shadow-[0_0_14px_#ffffff] pointer-events-none" />
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Orbit Step Ticker & Gesture Cue */}
      <div className="relative z-20 max-w-xl mx-auto mt-6 flex flex-col sm:flex-row items-center justify-between gap-3 px-4 py-2 rounded-full bg-white/[0.04] border border-white/15 backdrop-blur-md text-[11px] font-mono text-neutral-300">
        <div className="flex items-center gap-2">
          <MoveHorizontal className="w-3.5 h-3.5 text-white animate-pulse" />
          <span>Drag horizontally to rotate 360° or select engine:</span>
        </div>

        {/* Numbered Dots */}
        <div className="flex items-center gap-1.5">
          {ACADEMIC_DOCS.map((doc, i) => (
            <button
              key={doc.id}
              onClick={() => rotateToIndex(i)}
              className={`w-6 h-6 rounded-full flex items-center justify-center font-bold text-[10px] transition-all ${
                activeCardIndex === i 
                  ? "bg-white text-black shadow-[0_0_12px_rgba(255,255,255,0.8)] scale-110" 
                  : "bg-white/10 text-neutral-400 hover:text-white hover:bg-white/20"
              }`}
              title={doc.shortTitle}
            >
              {i + 1}
            </button>
          ))}
        </div>
      </div>

      {/* =========================================================================
       * DETAILED ARCHITECTURE MODAL (Deep Inspection)
       * ========================================================================= */}
      <AnimatePresence>
        {selectedDocForModal && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/85 backdrop-blur-md">
            <motion.div
              initial={{ opacity: 0, scale: 0.94 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.94 }}
              className="relative w-full max-w-2xl bg-black border border-white/40 p-5 sm:p-6 md:p-8 rounded-2xl shadow-[0_0_50px_rgba(255,255,255,0.25)] text-left text-white max-h-[88dvh] overflow-y-auto"
            >
              {/* Close Button */}
              <button
                onClick={() => setSelectedDocForModal(null)}
                className="absolute top-4 right-4 sm:top-6 sm:right-6 p-2 rounded-full border border-white/20 text-neutral-300 hover:text-white hover:bg-white/10 transition"
              >
                <X className="w-5 h-5" />
              </button>

              <div className="flex flex-wrap items-center gap-2 mb-2 pr-10">
                <span className="px-2.5 py-0.5 bg-white text-black font-mono font-bold text-[10px] rounded uppercase">
                  {selectedDocForModal.category}
                </span>
                <span className="text-xs font-mono text-neutral-400">
                  Core Architecture Spec // {selectedDocForModal.year}
                </span>
              </div>

              <h2 className="text-xl md:text-2xl font-bold font-sans text-white mb-2 leading-tight">
                {selectedDocForModal.title}
              </h2>
              <p className="text-xs font-mono text-neutral-300 mb-6">
                Tech Stack: <span className="text-white font-bold">{selectedDocForModal.techStack}</span>
              </p>

              {/* Sections Breakdown */}
              <div className="space-y-4 text-xs">
                <div className="p-4 bg-white/[0.03] border border-white/20 rounded-lg">
                  <span className="text-white font-mono font-bold block mb-1 uppercase tracking-wider text-[11px]">
                    1. Architecture Overview & Role:
                  </span>
                  <p className="text-neutral-300 leading-relaxed">{selectedDocForModal.sections.abstract}</p>
                </div>

                <div className="p-4 bg-white/[0.03] border border-white/20 rounded-lg">
                  <span className="text-white font-mono font-bold block mb-1 uppercase tracking-wider text-[11px]">
                    2. Implementation & Algorithms:
                  </span>
                  <p className="text-neutral-300 leading-relaxed">{selectedDocForModal.sections.methods}</p>
                </div>

                <div className="p-4 bg-white/[0.03] border border-white/35 rounded-lg shadow-[0_0_20px_rgba(255,255,255,0.06)]">
                  <div className="flex items-center justify-between mb-1.5">
                    <span className="text-white font-mono font-bold uppercase tracking-wider text-[11px]">
                      3. Production Pipeline Audit & Verification:
                    </span>
                    <span className="text-[10px] bg-white text-black font-mono font-bold px-2 py-0.5 rounded">
                      ACTIVE SPEC
                    </span>
                  </div>
                  <p className="text-neutral-200 leading-relaxed italic">{selectedDocForModal.chunkSnippet}</p>
                </div>

                <div className="p-4 bg-white/[0.03] border border-white/20 rounded-lg flex items-center justify-between">
                  <span className="text-neutral-400 font-mono">Performance Benchmark:</span>
                  <span className="text-white font-mono font-bold text-sm">
                    {selectedDocForModal.keyMetric}
                  </span>
                </div>
              </div>

              {/* Actions */}
              <div className="mt-6 pt-4 border-t border-white/20 flex flex-wrap items-center justify-between gap-3">
                <span className="text-[11px] font-mono text-neutral-400">
                  Built for evidence-grounded academic research workflows
                </span>

                <Link
                  href="/papers"
                  className="px-5 py-2.5 bg-white text-black font-mono font-bold text-xs uppercase tracking-wider rounded-lg hover:bg-neutral-200 transition flex items-center gap-2 shadow-[0_0_20px_rgba(255,255,255,0.4)]"
                >
                  Open Paper Discovery <ArrowRight className="w-4 h-4" />
                </Link>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}
