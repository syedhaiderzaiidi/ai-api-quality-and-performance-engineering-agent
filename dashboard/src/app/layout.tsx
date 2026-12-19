import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI API Quality & Performance Engineering Agent",
  description:
    "Enterprise autonomous API testing, security validation, Grafana k6 performance engineering, oasdiff migration parity, and Playwright regression platform.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#0b0f19] text-slate-100 antialiased">{children}</body>
    </html>
  );
}
