"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { GraduationCap, LogOut, Menu, X } from "lucide-react";
import { useState } from "react";
import { authApi } from "@/lib/api";
import type { StudentProfile, User } from "@/lib/types";

interface AppShellProps {
  user: User;
  students: StudentProfile[];
  activeStudent: StudentProfile | null;
  onSelectStudent?: (id: string) => void;
  children: React.ReactNode;
}

const NAV_ITEMS = [
  { href: "/search", label: "University Search" },
  { href: "/dashboard", label: "Dashboard" },
  { href: "/milestones", label: "Milestones" },
  { href: "/tasks", label: "Tasks" },
  { href: "/deadlines", label: "Deadlines" },
  { href: "/colleges", label: "Colleges" },
  { href: "/grades", label: "Grades" },
  { href: "/weekly-review", label: "Weekly Review" },
  { href: "/import-export", label: "Excel" },
  { href: "/settings", label: "Settings" },
];

export function AppShell({
  user,
  students,
  activeStudent,
  onSelectStudent,
  children,
}: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [mobileOpen, setMobileOpen] = useState(false);

  async function handleLogout() {
    try {
      await authApi.logout();
    } finally {
      router.push("/login");
    }
  }

  return (
    <div className="min-h-screen bg-[#FFFFFF] text-[#000000] flex flex-col">
      <header className="border-b-2 border-[#000000] bg-[#FFFFFF]">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Link
              href="/dashboard"
              className="flex items-center gap-2 font-bold text-lg tracking-tight no-underline"
            >
              <span className="inline-flex items-center justify-center w-9 h-9 bg-[#C9A227] border-2 border-[#000000]">
                <GraduationCap className="w-5 h-5 text-[#000000]" aria-hidden="true" />
              </span>
              <span>UniTracker</span>
            </Link>
            {activeStudent && (
              <span className="hidden md:inline-block text-xs font-semibold px-2.5 py-1 border border-[#000000] bg-[#C9A227] text-[#000000]">
                {activeStudent.intake} · {activeStudent.target_country}
              </span>
            )}
          </div>

          <div className="flex items-center gap-3">
            {students.length > 0 && activeStudent && onSelectStudent && (
              <label className="hidden sm:flex items-center gap-2 text-sm font-medium">
                <span className="sr-only">Active student</span>
                <select
                  aria-label="Active student"
                  value={activeStudent.id}
                  onChange={(e) => onSelectStudent(e.target.value)}
                  className="border-2 border-[#000000] bg-[#FFFFFF] text-[#000000] px-2.5 py-1.5 text-sm font-semibold"
                >
                  {students.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.full_name} ({s.my_role || "Member"})
                    </option>
                  ))}
                </select>
              </label>
            )}

            <span className="hidden sm:inline-block text-sm font-medium border border-[#000000] px-2.5 py-1">
              {user.full_name} · {user.role}
            </span>

            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 border-2 border-[#000000] bg-[#FFFFFF] hover:bg-[#C9A227] text-[#000000] px-3 py-1.5 text-sm font-semibold cursor-pointer"
            >
              <LogOut className="w-4 h-4" aria-hidden="true" />
              <span className="hidden sm:inline">Sign out</span>
            </button>

            <button
              type="button"
              aria-label={mobileOpen ? "Close menu" : "Open menu"}
              onClick={() => setMobileOpen((v) => !v)}
              className="lg:hidden border-2 border-[#000000] p-1.5 bg-[#FFFFFF]"
            >
              {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
            </button>
          </div>
        </div>

        <nav
          aria-label="Primary navigation"
          className={`${
            mobileOpen ? "block" : "hidden"
          } lg:block border-t border-[#000000] bg-[#FFFFFF]`}
        >
          <div className="max-w-7xl mx-auto px-4 sm:px-6 flex flex-col lg:flex-row lg:items-center gap-1 py-2 overflow-x-auto">
            {NAV_ITEMS.map((item) => {
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  className={`px-3 py-1.5 text-sm font-semibold no-underline border-2 transition-none whitespace-nowrap ${
                    active
                      ? "bg-[#C9A227] text-[#000000] border-[#000000]"
                      : "bg-[#FFFFFF] text-[#000000] border-transparent hover:border-[#000000]"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </div>
        </nav>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">
        {children}
      </main>
    </div>
  );
}
