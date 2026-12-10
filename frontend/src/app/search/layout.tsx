import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "University Search & AI Research",
  description:
    "Search universities worldwide and generate source-verified admission deadlines, fees, scholarships, and eligibility reports.",
};

export default function SearchLayout({ children }: { children: React.ReactNode }) {
  return children;
}
