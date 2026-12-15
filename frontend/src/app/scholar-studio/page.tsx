"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function ScholarStudioPage() {
  const router = useRouter();
  useEffect(() => {
    router.replace("/papers");
  }, [router]);
  return null;
}
