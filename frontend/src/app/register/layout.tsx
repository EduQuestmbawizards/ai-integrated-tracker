import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Create Account",
  description: "Create your UniTracker student, parent, or counselor account.",
};

export default function RegisterLayout({ children }: { children: React.ReactNode }) {
  return children;
}
