import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "UniTracker — University Application Tracker & AI Research",
    template: "%s | UniTracker",
  },
  description:
    "Plan global university applications with verified AI research, cycle-aware deadlines, milestones, WBS tasks, net-price calculators, and Excel import/export.",
  applicationName: "UniTracker",
  keywords: [
    "university application tracker",
    "college application planner",
    "study abroad tracker",
    "admissions deadlines",
    "scholarship net price calculator",
    "UniTracker",
  ],
  robots: {
    index: true,
    follow: true,
  },
  openGraph: {
    type: "website",
    siteName: "UniTracker",
    title: "UniTracker — University Application Tracker & AI Research",
    description:
      "Verified AI university research, cycle-aware deadlines, milestones, tasks, and net-price tracking for global applicants.",
    images: [
      {
        url: "/logo.jpg",
        width: 1200,
        height: 400,
        alt: "UniTracker — University Application Tracker",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "UniTracker — University Application Tracker & AI Research",
    description:
      "Verified AI university research, cycle-aware deadlines, milestones, tasks, and net-price tracking.",
    images: ["/logo.jpg"],
  },
  icons: {
    icon: "/favicon.jpg",
    apple: "/favicon.jpg",
  },
};

const JSON_LD = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "UniTracker",
  applicationCategory: "EducationalApplication",
  operatingSystem: "Web",
  description:
    "University application tracker with verified AI research, cycle-aware deadlines, milestones, tasks, and cost estimation.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#FFFFFF] text-[#000000] antialiased">
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(JSON_LD) }}
        />
        {children}
      </body>
    </html>
  );
}
