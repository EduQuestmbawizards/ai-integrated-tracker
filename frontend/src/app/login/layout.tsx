import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Sign in",
  description: "Sign in to UniTracker to manage university applications, deadlines, and AI research.",
};

export default function LoginLayout({ children }: { children: React.ReactNode }) {
  return children;
}
