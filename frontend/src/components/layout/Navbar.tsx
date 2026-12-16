"use client";

import Link from "next/link";

export default function Navbar() {
  const handleOpenMenu = () => {
    window.dispatchEvent(new CustomEvent("researchlens:open-mobile-sidebar"));
  };

  return (
    <header className="md:hidden sticky top-0 z-30 bg-royal-900 text-white px-4 py-3 flex items-center justify-between border-b border-royal-800 shadow-sm shrink-0">
      <Link href="/dashboard" className="min-w-0 flex items-center">
        <img
          src="/images/researchlens-logo-dark.png"
          alt="ResearchLens"
          className="h-8 w-auto object-contain object-left"
        />
      </Link>

      <button
        type="button"
        onClick={handleOpenMenu}
        className="px-3 py-1.5 rounded-lg bg-royal-800 hover:bg-royal-700 border border-royal-600/60 text-xs font-bold text-white shrink-0 transition"
      >
        Menu
      </button>
    </header>
  );
}
