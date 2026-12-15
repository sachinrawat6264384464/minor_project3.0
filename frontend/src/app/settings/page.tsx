"use client";

import { useState, useEffect } from "react";
import Sidebar from "@/components/layout/Sidebar";
import Navbar from "@/components/layout/Navbar";
import { apiRequest } from "@/lib/api";

export default function SettingsPage() {
  const [responseMode, setResponseMode] = useState("balanced");
  const [topK, setTopK] = useState(5);
  const [enablePrecisionFilter, setEnablePrecisionFilter] = useState(true);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const loadPrefs = async () => {
      try {
        const data = await apiRequest<{
          response_mode: string;
          top_k: number;
          enable_precision_filter: boolean;
        }>("/auth/preferences");
        if (data.response_mode) setResponseMode(data.response_mode);
        if (typeof data.top_k === "number") setTopK(data.top_k);
        if (typeof data.enable_precision_filter === "boolean") {
          setEnablePrecisionFilter(data.enable_precision_filter);
        }
      } catch {
        // Ignore if unauthenticated
      }
    };
    loadPrefs();
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErrorMsg(null);
    try {
      await apiRequest("/auth/preferences", {
        method: "PUT",
        body: JSON.stringify({
          response_mode: responseMode,
          top_k: topK,
          enable_precision_filter: enablePrecisionFilter,
        }),
      });
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to save preferences.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex h-screen overflow-hidden bg-canvas">
      <Sidebar />

      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-y-auto">
        <Navbar />

        <main className="p-4 sm:p-6 md:p-8 max-w-4xl mx-auto w-full">
          {/* Header */}
          <div className="flex items-center justify-between mb-6 sm:mb-8 pb-4 sm:pb-6 border-b border-royal-border">
            <div>
              <h1 className="text-xl sm:text-2xl font-extrabold text-slate-900 tracking-tight">Settings &amp; Preferences</h1>
              <p className="text-xs text-slate-500 mt-1">Configure answer style and passage retrieval depth for your workspace.</p>
            </div>
          </div>

          <form onSubmit={handleSave} className="space-y-5 sm:space-y-6">
            {/* Response Mode */}
            <div className="glass-royal-card p-4 sm:p-6 rounded-2xl space-y-4">
              <h3 className="text-sm font-bold text-slate-900">
                Response Style
              </h3>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <label className={`p-4 rounded-xl border cursor-pointer transition flex flex-col justify-between ${
                  responseMode === "balanced" ? "border-royal-600 bg-royal-50/60" : "border-slate-200 hover:border-royal-300"
                }`}>
                  <div className="flex items-center justify-between mb-2">
                    <span className="font-bold text-xs text-slate-900">Balanced (Fast)</span>
                    <input
                      type="radio"
                      name="responseMode"
                      checked={responseMode === "balanced"}
                      onChange={() => setResponseMode("balanced")}
                    />
                  </div>
                  <p className="text-[11px] text-slate-500">Quick, concise paper summaries and Q&amp;A answers.</p>
                </label>

                <label className={`p-4 rounded-xl border cursor-pointer transition flex flex-col justify-between ${
                  responseMode === "detailed" ? "border-royal-600 bg-royal-50/60" : "border-slate-200 hover:border-royal-300"
                }`}>
                  <div className="flex items-center justify-between mb-2">
                    <span className="font-bold text-xs text-slate-900">Detailed (Deep Analysis)</span>
                    <input
                      type="radio"
                      name="responseMode"
                      checked={responseMode === "detailed"}
                      onChange={() => setResponseMode("detailed")}
                    />
                  </div>
                  <p className="text-[11px] text-slate-500">Extended multi-paper comparison and thorough gap synthesis.</p>
                </label>
              </div>
            </div>

            {/* Search Parameters */}
            <div className="glass-royal-card p-4 sm:p-6 rounded-2xl space-y-4">
              <h3 className="text-sm font-bold text-slate-900">
                Search &amp; Citation Parameters
              </h3>

              <div className="space-y-4 text-xs">
                <div>
                  <div className="flex justify-between font-semibold text-slate-700 mb-1">
                    <span>Supporting Passages per Answer ({topK} Passages)</span>
                  </div>
                  <input
                    type="range"
                    min={3}
                    max={15}
                    value={topK}
                    onChange={(e) => setTopK(Number(e.target.value))}
                    className="w-full accent-royal-600"
                  />
                </div>

                <div className="pt-2">
                  <label className="flex items-center gap-2 cursor-pointer font-semibold text-slate-700">
                    <input
                      type="checkbox"
                      checked={enablePrecisionFilter}
                      onChange={(e) => setEnablePrecisionFilter(e.target.checked)}
                      className="rounded text-royal-600 focus:ring-royal-500"
                    />
                    Enable strict precision passage filtering
                  </label>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between pt-4">
              {errorMsg ? (
                <span className="text-xs font-bold text-rose-600">{errorMsg}</span>
              ) : saved ? (
                <span className="text-xs font-bold text-emerald-600">
                  Preferences saved!
                </span>
              ) : <span />}

              <button
                type="submit"
                disabled={saving}
                className="px-6 py-2.5 bg-royal-gradient hover:opacity-95 text-white font-bold text-xs rounded-xl shadow-royal disabled:opacity-60"
              >
                {saving ? "Saving..." : "Save Preferences"}
              </button>
            </div>
          </form>
        </main>
      </div>
    </div>
  );
}
