import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "University Application Tracker",
  description: "Structured university application planner with verified AI research.",
  icons: {
    icon: "/favicon.jpg",
    apple: "/favicon.jpg",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#FFFFFF] text-[#000000] antialiased">
        {children}
      </body>
    </html>
  );
}
