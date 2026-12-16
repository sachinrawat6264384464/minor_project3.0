"use client";

import { motion } from "framer-motion";
import { ArrowDown, ArrowRight, FileSearch, Layers } from "lucide-react";

/**
 * Editorial Problem -> Solution -> Impact visual flow section with pure SVG gradient
 * wave curve, circular icon medallions, elevated Solution centerpiece, and subtle motion.
 */
export default function ProblemSolutionImpactFlow() {
  return (
    <div className="mb-14 sm:mb-16">
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-white via-[#f9fbff] to-[#ebf3ff] border border-slate-200/90 shadow-[0_24px_70px_rgba(15,23,42,0.22)] p-6 sm:p-10 md:p-12 text-slate-900">
        {/* Soft Blue Top-Right Vector Wave Accent (Crisp Native SVG) */}
        <svg
          aria-hidden="true"
          viewBox="0 0 600 260"
          className="pointer-events-none absolute -top-6 -right-10 w-[340px] sm:w-[480px] h-auto opacity-85"
        >
          <defs>
            <linearGradient id="psiTopRightWaveA" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stopColor="#dbeafe" stopOpacity="0.35" />
              <stop offset="55%" stopColor="#93c5fd" stopOpacity="0.45" />
              <stop offset="100%" stopColor="#60a5fa" stopOpacity="0.25" />
            </linearGradient>
            <linearGradient id="psiTopRightWaveB" x1="0%" y1="20%" x2="100%" y2="90%">
              <stop offset="0%" stopColor="#eff6ff" stopOpacity="0.2" />
              <stop offset="100%" stopColor="#bfdbfe" stopOpacity="0.65" />
            </linearGradient>
          </defs>
          <path
            d="M110,0 C210,75 290,155 420,120 C515,94 555,40 600,15 L600,220 C495,215 415,175 305,190 C215,202 150,115 80,0 Z"
            fill="url(#psiTopRightWaveA)"
          />
          <path
            d="M235,0 C310,65 375,112 475,92 C540,78 572,38 600,18 L600,150 C520,160 445,125 360,130 C285,134 250,65 205,0 Z"
            fill="url(#psiTopRightWaveB)"
          />
        </svg>

        {/* Top Editorial Header Split Row */}
        <motion.div
          initial={{ opacity: 0, y: 14 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.25 }}
          transition={{ duration: 0.45, ease: "easeOut" }}
          className="relative z-10 grid grid-cols-1 lg:grid-cols-12 gap-5 lg:gap-6 items-center mb-10 lg:mb-12"
        >
          <div className="lg:col-span-5">
            <h3 className="text-2xl sm:text-3xl md:text-[34px] font-black tracking-tight text-[#0b132b] leading-[1.14]">
              Research Made
              <br />
              Faster, Deeper &amp;
              <br />
              <span className="relative inline-block text-[#1d6ef2]">
                More Reliable
                <svg
                  aria-hidden="true"
                  viewBox="0 0 240 16"
                  className="w-full h-3 mt-0.5 overflow-visible"
                  preserveAspectRatio="none"
                >
                  <path
                    d="M3,10 Q118,2 237,8"
                    fill="none"
                    stroke="#2563eb"
                    strokeWidth="3.2"
                    strokeLinecap="round"
                  />
                </svg>
              </span>
            </h3>
          </div>

          <div className="hidden lg:flex lg:col-span-1 justify-center">
            <div className="w-px h-14 bg-slate-400/75" />
          </div>

          <div className="lg:col-span-6">
            <p className="text-sm sm:text-[15.5px] font-medium text-slate-800 leading-relaxed max-w-xl">
              An AI-powered research intelligence platform that helps researchers discover, analyze, and organize academic literature with verified, evidence-backed insights.
            </p>
          </div>
        </motion.div>

        {/* Desktop Continuous Gradient Wave + 3-Stage Flow */}
        <div className="relative z-10 hidden lg:block pt-2 pb-2">
          {/* Continuous Wave Curve Connecting Problem -> Solution -> Impact */}
          <svg
            aria-hidden="true"
            viewBox="0 0 1200 320"
            className="pointer-events-none absolute inset-x-0 top-0 w-full h-[310px]"
            preserveAspectRatio="none"
          >
            <defs>
              <linearGradient id="psiWaveStroke" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#fbcfe8" stopOpacity="0.1" />
                <stop offset="16%" stopColor="#f472b6" stopOpacity="0.7" />
                <stop offset="32%" stopColor="#a78bfa" stopOpacity="0.85" />
                <stop offset="50%" stopColor="#3b82f6" stopOpacity="0.9" />
                <stop offset="68%" stopColor="#38bdf8" stopOpacity="0.85" />
                <stop offset="84%" stopColor="#34d399" stopOpacity="0.75" />
                <stop offset="100%" stopColor="#a7f3d0" stopOpacity="0.1" />
              </linearGradient>

              <linearGradient id="psiWaveHalo" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#f472b6" stopOpacity="0" />
                <stop offset="20%" stopColor="#f472b6" stopOpacity="0.16" />
                <stop offset="50%" stopColor="#60a5fa" stopOpacity="0.22" />
                <stop offset="80%" stopColor="#34d399" stopOpacity="0.16" />
                <stop offset="100%" stopColor="#34d399" stopOpacity="0" />
              </linearGradient>
            </defs>

            {/* Soft Wave Glow Trail */}
            <path
              d="M 10,210 C 75,90 125,44 190,44 C 265,44 315,154 388,158 C 460,162 515,152 600,152 C 685,152 740,162 812,158 C 885,154 935,44 1010,44 C 1075,44 1125,90 1190,210"
              fill="none"
              stroke="url(#psiWaveHalo)"
              strokeWidth="12"
              strokeLinecap="round"
            />

            {/* Crisp Primary Wave Stroke */}
            <path
              d="M 10,210 C 75,90 125,44 190,44 C 265,44 315,154 388,158 C 460,162 515,152 600,152 C 685,152 740,162 812,158 C 885,154 935,44 1010,44 C 1075,44 1125,90 1190,210"
              fill="none"
              stroke="url(#psiWaveStroke)"
              strokeWidth="3.2"
              strokeLinecap="round"
            />

            {/* Animated Flow Pulse Traveling Left -> Right */}
            <path
              d="M 10,210 C 75,90 125,44 190,44 C 265,44 315,154 388,158 C 460,162 515,152 600,152 C 685,152 740,162 812,158 C 885,154 935,44 1010,44 C 1075,44 1125,90 1190,210"
              fill="none"
              stroke="#ffffff"
              strokeWidth="3"
              strokeLinecap="round"
              strokeDasharray="36 220"
              opacity="0.7"
            >
              <animate
                attributeName="stroke-dashoffset"
                from="256"
                to="0"
                dur="4.2s"
                repeatCount="indefinite"
              />
            </path>
          </svg>

          <div className="relative grid grid-cols-12 items-start min-h-[320px]">
            {/* STAGE 1: PROBLEM */}
            <motion.div
              initial={{ opacity: 0, y: 18 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true, amount: 0.25 }}
              transition={{ duration: 0.45, delay: 0.05 }}
              className="col-span-4 flex flex-col items-center text-center pt-1 px-4"
            >
              <div className="w-[78px] h-[78px] rounded-full bg-white p-1.5 border border-rose-200/90 shadow-[0_10px_28px_rgba(244,63,94,0.16)] mb-3.5 transition-transform duration-300 hover:-translate-y-1">
                <div className="w-full h-full rounded-full bg-gradient-to-br from-rose-50 to-rose-100/90 border border-rose-200 flex items-center justify-center">
                  <FileSearch className="w-8 h-8 text-rose-700" strokeWidth={1.9} />
                </div>
              </div>

              <span className="px-6 py-1 rounded-full bg-rose-100/95 text-[#3b0a18] font-bold text-sm tracking-tight mb-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.85)]">
                Problem
              </span>

              <p className="text-[13.5px] leading-[1.55] text-slate-800 max-w-[265px]">
                Research is slow, fragmented, and often unreliable due to manual reading, complex comparison, and hallucinated AI outputs.
              </p>
            </motion.div>

            {/* STAGE 2: SOLUTION + LEFT/RIGHT CONNECTOR ARROWS */}
            <motion.div
              initial={{ opacity: 0, scale: 0.94 }}
              whileInView={{ opacity: 1, scale: 1 }}
              viewport={{ once: true, amount: 0.25 }}
              transition={{ duration: 0.5, delay: 0.14 }}
              className="col-span-4 relative flex items-center justify-center pt-1"
            >
              {/* Left Circular Arrow Connector */}
              <div
                aria-hidden="true"
                className="absolute -left-5 top-[132px] z-20 w-10 h-10 rounded-full bg-white border border-indigo-200 shadow-[0_8px_22px_rgba(99,102,241,0.22)] flex items-center justify-center text-[#1d6ef2]"
              >
                <ArrowRight className="w-4 h-4" strokeWidth={2.5} />
              </div>

              {/* Elevated Center White Frosted Sphere */}
              <div className="relative z-10 w-[285px] xl:w-[305px] h-[285px] xl:h-[305px] rounded-full bg-gradient-to-b from-white via-[#fbfdff] to-[#e9f2ff] border-2 border-white shadow-[0_22px_55px_rgba(37,99,235,0.18),0_0_0_1px_rgba(191,219,254,0.8)] flex flex-col items-center justify-center px-7 text-center transition-transform duration-300 hover:scale-[1.02]">
                {/* Inner Radial Highlight Ring */}
                <div className="pointer-events-none absolute inset-2 rounded-full border border-sky-100/80" />

                <div className="w-16 h-16 rounded-full bg-gradient-to-br from-[#2563eb] to-[#1d4ed8] shadow-[0_10px_25px_rgba(37,99,235,0.38)] border-2 border-white/90 flex items-center justify-center mb-3">
                  <Layers className="w-8 h-8 text-white" strokeWidth={2} />
                </div>

                <span className="px-6 py-1 rounded-full bg-[#cfe0ff] text-[#0b132b] font-bold text-sm tracking-tight mb-2.5">
                  Solution
                </span>

                <p className="text-[13px] xl:text-[13.5px] leading-[1.52] text-slate-800 font-medium">
                  ResearchLens.ai automates the research workflow using Hybrid RAG, extracting key insights and verifying evidence at the page level.
                </p>
              </div>

              {/* Right Circular Arrow Connector */}
              <div
                aria-hidden="true"
                className="absolute -right-5 top-[132px] z-20 w-10 h-10 rounded-full bg-white border border-sky-200 shadow-[0_8px_22px_rgba(14,165,233,0.22)] flex items-center justify-center text-[#1d6ef2]"
              >
                <ArrowRight className="w-4 h-4" strokeWidth={2.5} />
              </div>
            </motion.div>

            {/* STAGE 3: IMPACT */}
            <motion.div
              initial={{ opacity: 0, y: 18 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true, amount: 0.25 }}
              transition={{ duration: 0.45, delay: 0.22 }}
              className="col-span-4 flex flex-col items-center text-center pt-1 px-4"
            >
              <div className="w-[78px] h-[78px] rounded-full bg-white p-1.5 border border-emerald-200/90 shadow-[0_10px_28px_rgba(16,185,129,0.16)] mb-3.5 transition-transform duration-300 hover:-translate-y-1">
                <div className="w-full h-full rounded-full bg-gradient-to-br from-emerald-50 to-emerald-100/90 border border-emerald-200 flex items-center justify-center">
                  {/* Ascending Growth Bars + Arrow (Crisp Vector SVG) */}
                  <svg
                    aria-hidden="true"
                    viewBox="0 0 36 36"
                    className="w-8 h-8"
                  >
                    <rect x="6" y="22" width="5" height="8" rx="1.2" fill="#16a34a" />
                    <rect x="14" y="17" width="5" height="13" rx="1.2" fill="#15803d" />
                    <rect x="22" y="12" width="5" height="18" rx="1.2" fill="#166534" />
                    <path
                      d="M7,17 L16,12 L26,6 M21.5,5.5 L26.5,5.5 L26.5,10.5"
                      fill="none"
                      stroke="#16a34a"
                      strokeWidth="2.3"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </div>
              </div>

              <span className="px-6 py-1 rounded-full bg-emerald-100/95 text-[#062e1b] font-bold text-sm tracking-tight mb-3 shadow-[inset_0_1px_0_rgba(255,255,255,0.85)]">
                Impact
              </span>

              <p className="text-[13.5px] leading-[1.55] text-slate-800 max-w-[265px]">
                Faster literature review, evidence-grounded answers, and a more systematic way to understand, analyze, and organize research papers.
              </p>
            </motion.div>
          </div>
        </div>

        {/* Mobile & Tablet Clean Vertical Flow */}
        <div className="relative z-10 lg:hidden flex flex-col items-center gap-3.5">
          {/* Problem Card */}
          <div className="w-full max-w-md rounded-2xl bg-white/95 border border-rose-200 p-5 text-center shadow-sm">
            <div className="w-14 h-14 mx-auto rounded-full bg-rose-50 border border-rose-200 flex items-center justify-center mb-2.5">
              <FileSearch className="w-6 h-6 text-rose-700" strokeWidth={1.9} />
            </div>
            <span className="inline-block px-5 py-0.5 rounded-full bg-rose-100 text-[#3b0a18] font-bold text-xs mb-2">
              Problem
            </span>
            <p className="text-xs sm:text-sm text-slate-800 leading-relaxed">
              Research is slow, fragmented, and often unreliable due to manual reading, complex comparison, and hallucinated AI outputs.
            </p>
          </div>

          <div className="w-8 h-8 rounded-full bg-white border border-indigo-200 shadow-sm flex items-center justify-center text-[#1d6ef2]">
            <ArrowDown className="w-4 h-4" />
          </div>

          {/* Solution Elevated Circle/Card */}
          <div className="w-full max-w-md rounded-3xl bg-gradient-to-b from-white to-[#ebf3ff] border-2 border-white shadow-[0_14px_35px_rgba(37,99,235,0.16)] p-6 text-center">
            <div className="w-14 h-14 mx-auto rounded-full bg-gradient-to-br from-[#2563eb] to-[#1d4ed8] shadow-md flex items-center justify-center mb-2.5">
              <Layers className="w-7 h-7 text-white" strokeWidth={2} />
            </div>
            <span className="inline-block px-5 py-0.5 rounded-full bg-[#cfe0ff] text-[#0b132b] font-bold text-xs mb-2">
              Solution
            </span>
            <p className="text-xs sm:text-sm text-slate-800 font-medium leading-relaxed">
              ResearchLens.ai automates the research workflow using Hybrid RAG, extracting key insights and verifying evidence at the page level.
            </p>
          </div>

          <div className="w-8 h-8 rounded-full bg-white border border-sky-200 shadow-sm flex items-center justify-center text-[#1d6ef2]">
            <ArrowDown className="w-4 h-4" />
          </div>

          {/* Impact Card */}
          <div className="w-full max-w-md rounded-2xl bg-white/95 border border-emerald-200 p-5 text-center shadow-sm">
            <div className="w-14 h-14 mx-auto rounded-full bg-emerald-50 border border-emerald-200 flex items-center justify-center mb-2.5">
              <svg aria-hidden="true" viewBox="0 0 36 36" className="w-7 h-7">
                <rect x="6" y="22" width="5" height="8" rx="1.2" fill="#16a34a" />
                <rect x="14" y="17" width="5" height="13" rx="1.2" fill="#15803d" />
                <rect x="22" y="12" width="5" height="18" rx="1.2" fill="#166534" />
                <path
                  d="M7,17 L16,12 L26,6 M21.5,5.5 L26.5,5.5 L26.5,10.5"
                  fill="none"
                  stroke="#16a34a"
                  strokeWidth="2.3"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <span className="inline-block px-5 py-0.5 rounded-full bg-emerald-100 text-[#062e1b] font-bold text-xs mb-2">
              Impact
            </span>
            <p className="text-xs sm:text-sm text-slate-800 leading-relaxed">
              Faster literature review, evidence-grounded answers, and a more systematic way to understand, analyze, and organize research papers.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
