"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { authApi, studentsApi } from "@/lib/api";

export default function HomePage() {
  const router = useRouter();

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const me = await authApi.me();
        if (!active) return;
        if (me.role === "Admin") {
          router.replace("/admin");
          return;
        }
        const list = await studentsApi.list();
        if (!active) return;
        if (list.length === 0) {
          router.replace("/onboarding");
        } else {
          router.replace("/search");
        }
      } catch {
        if (active) router.replace("/login");
      }
    })();
    return () => {
      active = false;
    };
  }, [router]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#FFFFFF] text-[#000000] p-6">
      <div className="border-2 border-[#000000] p-8 max-w-sm w-full text-center">
        <div className="w-8 h-8 border-2 border-[#000000] bg-[#C9A227] mx-auto mb-3" />
        <p className="font-bold text-base">Loading University Application Tracker…</p>
      </div>
    </div>
  );
}
