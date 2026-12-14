import "./globals.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "ResearchLens.ai — AI Research Paper & Literature Intelligence Platform",
  description: "Full-stack AI Platform for academic discovery, PDF RAG indexing, evidence-grounded Q&A, structured research extraction, and literature gap analysis.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="bg-black text-white antialiased min-h-screen selection:bg-white selection:text-black" suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
