"use client";

import React, { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { ToggleWarsFooter } from "@/components/ToggleWarsFooter";

export function AppShell({ children }: { children: React.ReactNode }) {
  const [navOpen, setNavOpen] = useState(false);
  const pathname = usePathname();
  const isLanding = pathname === "/";

  useEffect(() => {
    const isExtensionNoise = (msg: string, stack = "") =>
      stack.includes("chrome-extension://") ||
      stack.includes("moz-extension://") ||
      msg.includes("Failed to connect to MetaMask");

    const onRejection = (e: PromiseRejectionEvent) => {
      const reason = e.reason;
      const msg = String(reason?.message ?? reason ?? "");
      const stack = String(reason?.stack ?? "");
      if (isExtensionNoise(msg, stack)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    };

    const onError = (e: ErrorEvent) => {
      const msg = String(e.message ?? "");
      const stack = String(e.filename ?? "") + String(e.error?.stack ?? "");
      if (isExtensionNoise(msg, stack)) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    };

    window.addEventListener("unhandledrejection", onRejection, true);
    window.addEventListener("error", onError, true);
    return () => {
      window.removeEventListener("unhandledrejection", onRejection, true);
      window.removeEventListener("error", onError, true);
    };
  }, []);

  return (
    <div className={`relative z-10 flex flex-col ${isLanding ? "h-screen overflow-hidden" : "min-h-screen"}`}>
      {!isLanding ? <NavBar open={navOpen} setOpen={setNavOpen} /> : null}
      <main
        className={`relative z-10 mx-auto w-full max-w-[1280px] flex-1 px-4 sm:px-8 transition-[padding-top] duration-500 ease-out ${
          isLanding ? "h-full overflow-hidden py-0" : `pb-64 ${navOpen ? "pt-28" : "pt-12"}`
        }`}
      >
        {children}
      </main>
      <ToggleWarsFooter />
    </div>
  );
}
