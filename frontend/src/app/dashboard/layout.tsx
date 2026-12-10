import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Dashboard",
  description: "Track milestones, WBS tasks, cycle-aware deadlines, and college outcomes.",
};

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return children;
}
