import type { Metadata } from "next";
import { Silkscreen, VT323 } from "next/font/google";
import "./globals.css";
import { AppShell } from "@/components/AppShell";
import { FlagTraceBackground } from "@/components/FlagTraceBackground";

const silkscreen = Silkscreen({
  subsets: ["latin"],
  weight: ["400", "700"],
  variable: "--font-display",
});

const vt323 = VT323({
  subsets: ["latin"],
  weight: "400",
  variable: "--font-ui",
});

export const metadata: Metadata = {
  title: "FlagTrace — Record. Understand. Guard. Recover.",
  description: "Open-source reliability layer for Flagsmith",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${silkscreen.variable} ${vt323.variable}`}>
      <body className="relative min-h-screen bg-[var(--bg)] font-sans text-[var(--ink)] antialiased selection:bg-[var(--accent)] selection:text-black">
        <FlagTraceBackground />
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
