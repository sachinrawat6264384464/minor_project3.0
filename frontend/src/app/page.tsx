"use client";

import Link from "next/link";
import { LogIn, UserPlus } from "lucide-react";

import FloatingRAGBot, { openAuthConcierge } from "@/components/ui/FloatingRAGBot";
import VectorPointGalaxyCanvas from "@/components/landing/VectorPointGalaxyCanvas";
import CylinderOrbitalShowcase3D from "@/components/landing/CylinderOrbitalShowcase3D";
import WhyYouNeedThisPlatform from "@/components/landing/WhyYouNeedThisPlatform";
import DashboardShowcaseGallery from "@/components/landing/DashboardShowcaseGallery";
import ResearchStudioOrbit360 from "@/components/landing/ResearchStudioOrbit360";
import { ResearchTorchDarkBackground } from "@/components/landing/ResearchTorchDarkBackground";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-black text-white font-sans selection:bg-white selection:text-black relative overflow-x-hidden">
      {/* Floating Corner Grounded RAG Chatbot Widget */}
      <FloatingRAGBot />

      {/* =========================================================================
       * CLEAN TRANSPARENT HEADER: NO BORDER, NO MENU, PERFECTLY ALIGNED
       * ========================================================================= */}
      <div className="sticky top-0 z-50 w-full px-4 sm:px-6 md:px-12 pt-4 sm:pt-6 pb-2 bg-transparent pointer-events-none">
        <header className="max-w-7xl mx-auto flex items-center justify-between gap-2 pointer-events-auto">
          
          {/* Left: Logo & Platform Identity */}
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <div className="w-8 h-8 sm:w-9 sm:h-9 rounded-xl bg-white text-black font-black text-xs sm:text-sm flex items-center justify-center shadow-[0_0_20px_rgba(255,255,255,0.7)] shrink-0">
              AI
            </div>
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-sm sm:text-lg font-black tracking-tight uppercase font-sans text-white truncate">
                ResearchLens<span className="text-slate-400">.ai</span>
              </span>
            </div>
          </div>

          {/* Right: Authentication Action Buttons (Opens Chatbot Concierge Directly) */}
          <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
            <button
              type="button"
              onClick={() => openAuthConcierge("login")}
              className="px-2.5 py-1.5 sm:px-4 sm:py-2 text-[11px] sm:text-[13px] font-sans font-semibold tracking-wider text-neutral-300 hover:text-white hover:bg-white/10 rounded-full transition flex items-center gap-1.5 border border-white/10 hover:border-white/30 backdrop-blur-md cursor-pointer"
            >
              <LogIn className="w-3 h-3 sm:w-3.5 sm:h-3.5" /> Sign In
            </button>
            <button
              type="button"
              onClick={() => openAuthConcierge("register")}
              className="px-3 py-1.5 sm:px-5 sm:py-2.5 bg-white hover:bg-neutral-200 text-black font-extrabold text-[11px] sm:text-[13px] font-sans tracking-wider rounded-full transition shadow-[0_0_25px_rgba(255,255,255,0.7)] flex items-center gap-1.5 cursor-pointer"
            >
              <UserPlus className="w-3 h-3 sm:w-3.5 sm:h-3.5" /> Sign Up
            </button>
          </div>

        </header>
      </div>

      {/* =========================================================================
       * HERO SECTION: COSMIC RAG PARTICLE STAGE + MOBILE-READY INTRO STRIP
       * ========================================================================= */}
      <section className="relative min-h-[66svh] sm:min-h-[88svh] flex flex-col items-center justify-end overflow-hidden pb-10 sm:pb-14 px-4">
        {/* Vector Point Galaxy Canvas in Background */}
        <div className="absolute inset-0 z-0">
          <VectorPointGalaxyCanvas interactive={true} />
        </div>

        {/* 3D Perspective Grid Floor on bottom of Hero */}
        <div className="absolute inset-x-0 bottom-0 h-[220px] sm:h-[260px] perspective-grid-floor opacity-35 pointer-events-none z-0" />

        {/* Concise Hero Positioning & CTA Strip (Eliminates empty viewport on iPhone) */}
        <div className="relative z-10 max-w-2xl mx-auto text-center space-y-3 sm:space-y-4">
          <p className="text-[11px] sm:text-sm text-neutral-300 font-sans leading-relaxed max-w-lg mx-auto px-2">
            AI research workspace for paper discovery, 9-dimension structured extraction, and citation-grounded literature gap analysis.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-2.5">
            <button
              type="button"
              onClick={() => openAuthConcierge("register")}
              className="px-4 py-2 sm:px-5 sm:py-2.5 rounded-full bg-white text-black font-extrabold text-[11px] sm:text-xs uppercase tracking-wider hover:bg-neutral-200 transition shadow-[0_0_24px_rgba(255,255,255,0.45)] cursor-pointer"
            >
              Get Started
            </button>
            <a
              href="#why-use-platform"
              className="px-4 py-2 sm:px-5 sm:py-2.5 rounded-full bg-white/10 hover:bg-white/20 text-white border border-white/25 font-bold text-[11px] sm:text-xs uppercase tracking-wider transition backdrop-blur-md"
            >
              Explore Platform
            </a>
          </div>
        </div>
      </section>

      {/* =========================================================================
       * CONTINUOUS ARCHITECTURAL BLUEPRINT GRID WRAPPER (HERO TO FOOTER)
       * ========================================================================= */}
      <div className="relative w-full blueprint-matrix-grid">
        {/* Interactive Dark Torch Effect with Secret Research Artifacts */}
        <ResearchTorchDarkBackground />

        {/* Subtle Ambient Radial Lighting for Cosmic Depth */}
        <div 
          className="pointer-events-none absolute inset-0 z-0 opacity-40"
          style={{
            background: "radial-gradient(ellipse 90% 60% at 50% 10%, rgba(255, 255, 255, 0.05), transparent 80%)",
          }}
        />

        {/* SECTION 1: WHY RESEARCHERS USE THIS */}
        <section id="why-use-platform" className="relative z-10 w-full bg-transparent">
          <WhyYouNeedThisPlatform />
        </section>

        {/* SECTION 2: 360° CYLINDRICAL ORBITAL PAPER SHOWCASE */}
        <section id="orbital-papers" className="relative z-10 bg-transparent">
          <CylinderOrbitalShowcase3D />
        </section>

        {/* SECTION 3: LIVE WORKSPACE SUITE GALLERY */}
        <section id="dashboard-gallery" className="relative z-10 bg-transparent">
          <DashboardShowcaseGallery />
        </section>

        {/* SECTION 4: 360° ROTATING RESEARCHLENS STUDIO ECOSYSTEM */}
        <section id="studio-orbit-360-section" className="relative z-10 bg-transparent">
          <ResearchStudioOrbit360 />
        </section>

      <footer className="relative z-10 bg-transparent pt-12 sm:pt-20 pb-28 sm:pb-36 px-4 sm:px-6 md:px-12 text-slate-400 text-xs font-mono">
        <div className="max-w-5xl mx-auto text-center mb-10 sm:mb-16">
          <h2 className="text-[28px] sm:text-5xl md:text-7xl lg:text-8xl font-black uppercase tracking-tight text-white font-sans mb-3 sm:mb-4 leading-[1.05] break-words">
            RESEARCHLENS.AI
          </h2>

          <p className="text-slate-400 text-xs sm:text-base md:text-lg max-w-3xl mx-auto font-sans leading-relaxed">
            Discover relevant literature, extract structured paper insights, identify research gaps with verified evidence, and export academic reports.
          </p>
        </div>

        <div className="max-w-6xl mx-auto grid grid-cols-1 md:grid-cols-3 gap-8 mb-10 pt-10 border-t border-white/10">
          <div>
            <div className="flex items-center gap-2.5 mb-3">
              <div className="w-7 h-7 rounded bg-white text-black font-black text-xs flex items-center justify-center shadow-[0_0_15px_rgba(255,255,255,0.7)]">
                AI
              </div>
              <div>
                <span className="text-sm font-black text-white uppercase font-sans tracking-tight block leading-tight">
                  ResearchLens<span className="text-slate-400">.ai</span>
                </span>
                <span className="text-[10px] font-mono text-slate-300 font-semibold tracking-wider uppercase block">
                  AI Research Intelligence
                </span>
              </div>
            </div>
            <p className="text-[11px] leading-relaxed text-slate-500">
              End-to-end academic literature organization, evidence-backed research Q&amp;A, and structured gap discovery.
            </p>
          </div>

          <div>
            <h4 className="font-bold text-white uppercase tracking-wider mb-3 text-[11px]">
              Workspace Features
            </h4>
            <ul className="space-y-1.5 text-[11px]">
              <li><Link href="/dashboard" className="hover:text-white transition">Research Dashboard</Link></li>
              <li><Link href="/papers" className="hover:text-white transition">Global Paper Discovery</Link></li>
              <li><Link href="/chat" className="hover:text-white transition">Research Chat Assistant</Link></li>
              <li><Link href="/reports" className="hover:text-white transition">Literature Reports</Link></li>
            </ul>
          </div>

          <div>
            <h4 className="font-bold text-white uppercase tracking-wider mb-3 text-[11px]">
              Export Formats
            </h4>
            <ul className="space-y-1.5 text-[11px]">
              <li>• Structured LaTeX Manuscripts (.tex)</li>
              <li>• Overleaf 1-Click Open</li>
              <li>• BibTeX Citation Export (.bib)</li>
              <li>• Markdown Literature Reviews</li>
            </ul>
          </div>
        </div>

        <div className="max-w-6xl mx-auto pt-6 border-t border-white/10 flex flex-col sm:flex-row items-center justify-between gap-4 text-[10px] text-slate-500">
          <div>
            © 2026 ResearchLens.ai. All rights reserved.
          </div>
          <div>
            Evidence-Grounded Academic Literature Platform
          </div>
        </div>

        {/* Grand Brand Display at Bottom of Footer */}
        <div className="pt-8 sm:pt-12 pb-6 text-center select-none border-t border-white/10 mt-8 sm:mt-10 overflow-hidden">
          <span className="text-[26px] sm:text-5xl md:text-6xl lg:text-7xl xl:text-8xl font-black uppercase tracking-tight text-transparent bg-clip-text bg-gradient-to-b from-white/80 via-white/50 to-white/20 font-sans block drop-shadow-[0_2px_20px_rgba(255,255,255,0.12)] break-words">
            RESEARCHLENS.AI
          </span>
        </div>
      </footer>
    </div>
  </div>
);
}
