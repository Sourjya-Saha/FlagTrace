"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRef } from "react";
import LiquidGlassButton from "@/components/LiquidGlassButton";

const LEFT_LINKS = [
  { href: "/dashboard", label: "Dashboard", exact: true },
  { href: "/timeline", label: "Timeline" },
  { href: "/flags/new_checkout", label: "Flags" },
];

const RIGHT_LINKS = [
  { href: "/experiments", label: "Experiments" },
  { href: "/rollouts", label: "Rollouts" },
  { href: "/policy", label: "Policy" },
];

export function NavBar({
  open,
  setOpen,
}: {
  open: boolean;
  setOpen: (v: boolean) => void;
}) {
  const pathname = usePathname();
  const navbarRef = useRef<HTMLDivElement | null>(null);

  const isActive = (href: string, exact = false) => {
    if (exact) {
      return pathname === "/dashboard" || pathname.startsWith("/incidents");
    }
    return pathname.startsWith(href.split("/").slice(0, 2).join("/"));
  };

  return (
    <>
      {/* Pull Handle (Always hangs at the top when closed) */}
      {!open ? (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="group fixed top-2.5 left-1/2 z-[9999] flex h-7 w-20 -translate-x-1/2 cursor-pointer items-center justify-center rounded-none border-2 border-[#e879f9]/85 bg-[#6d28d9] shadow-[inset_0_2px_0_rgba(255,255,255,0.28),inset_0_-3px_0_rgba(0,0,0,0.45),0_3px_0_#050312] transition-all duration-150 hover:-translate-y-[1px] hover:border-[#f0abfc] hover:bg-[#7e22ce] hover:shadow-[inset_0_2px_0_rgba(255,255,255,0.35),inset_0_-3px_0_rgba(0,0,0,0.45),0_4px_0_#050312] active:translate-y-[2px] active:shadow-[inset_0_2px_0_rgba(0,0,0,0.45),0_0_0_#050312]"
          title="Open Navigation"
        >
          <span className="h-[3px] w-8 bg-white shadow-[0_1px_0_rgba(0,0,0,0.6)] transition-transform duration-150 group-hover:scale-x-110" />
        </button>
      ) : null}

      {/* Desktop Backdrop */}
      <div
        className={`fixed inset-0 z-[9997] hidden transition-opacity duration-300 md:block ${
          open ? "pointer-events-auto opacity-100" : "pointer-events-none opacity-0"
        }`}
        onClick={() => setOpen(false)}
      />

      {/* Navbar Wrapper */}
      <div
        ref={navbarRef}
        className={`fixed top-0 left-0 z-[9998] h-screen w-full transition-all duration-500 ease-out md:h-auto ${
          open ? "translate-y-0 opacity-100" : "pointer-events-none -translate-y-full opacity-0"
        }`}
      >
        <div className="absolute inset-0 bg-black/40 backdrop-blur-md md:hidden" />

        {/* Desktop Navbar — perfectly symmetrical 3 | 3 floating liquid glass pills */}
        <div className="relative z-10 hidden w-full justify-center px-8 pt-6 md:flex" id="navbar">
          <div className="grid w-full max-w-[1160px] grid-cols-[1fr_auto_1fr] items-center gap-8">
            {/* Left Pill */}
            <div className="justify-self-end">
              <LiquidGlassButton
                as="div"
                className="flex w-[340px] select-none flex-row items-center justify-center !px-6 !py-3 shadow-2xl [&>span]:flex [&>span]:w-full [&>span]:items-center [&>span]:justify-between"
                variant="dark"
              >
                {LEFT_LINKS.map((item) => {
                  const active = isActive(item.href, item.exact);
                  return (
                    <Link
                      key={item.label}
                      href={item.href}
                      onClick={() => setOpen(false)}
                      className={`cursor-pointer font-serif text-[10px] tracking-wider transition-all duration-150 hover:scale-105 ${
                        active ? "text-[#e879f9]" : "text-white/90 hover:text-[#e879f9]"
                      }`}
                    >
                      {item.label}
                    </Link>
                  );
                })}
              </LiquidGlassButton>
            </div>

            {/* Center Branding Logo */}
            <div className="group relative flex items-center justify-self-center">
              <Link
                href="/"
                onClick={() => setOpen(false)}
                className="flex select-none items-center gap-2.5 transition-transform duration-300 hover:scale-105"
              >
                <div className="flex h-8 w-8 items-center justify-center border border-white bg-[#02010a] text-base leading-none">
                  <span className="font-serif text-white">F</span>
                  <span className="font-serif italic text-[#e879f9]">t</span>
                </div>
                <span className="font-sans text-xl font-bold tracking-wide">
                  <span className="font-serif font-medium italic text-[#e879f9] transition-colors duration-300 group-hover:text-white">
                    Flag&nbsp;
                  </span>
                  <span className="font-light text-white transition-colors duration-300 group-hover:text-[#e879f9]">
                  Trace
                  </span>
                  <span className="ml-[2px] font-extrabold text-[#e879f9]">.</span>
                </span>
              </Link>
            </div>

            {/* Right Pill (exact same width & padding as Left Pill) */}
            <div className="justify-self-start">
              <LiquidGlassButton
                as="div"
                className="flex w-[340px] select-none flex-row items-center justify-center !px-6 !py-3 shadow-2xl [&>span]:flex [&>span]:w-full [&>span]:items-center [&>span]:justify-between"
                variant="dark"
              >
                {RIGHT_LINKS.map((item) => {
                  const active = isActive(item.href);
                  return (
                    <Link
                      key={item.label}
                      href={item.href}
                      onClick={() => setOpen(false)}
                      className={`cursor-pointer font-serif text-[10px] tracking-wider transition-all duration-150 hover:scale-105 ${
                        active ? "text-[#e879f9]" : "text-white/90 hover:text-[#e879f9]"
                      }`}
                    >
                      {item.label}
                    </Link>
                  );
                })}
              </LiquidGlassButton>
            </div>
          </div>
        </div>

        {/* Mobile Navbar */}
        <div className="relative z-10 flex h-full w-full items-center justify-center md:hidden">
          <div className="mx-auto flex max-w-sm flex-col items-center justify-center gap-6 px-6">
            <Link
              href="/"
              onClick={() => setOpen(false)}
              className="mb-2 flex items-center gap-2.5"
            >
              <span className="font-sans text-3xl font-bold">
                <span className="font-serif font-medium italic text-[#e879f9]">Flag</span>
                <span className="font-light text-white">Trace</span>
                <span className="ml-[2px] font-extrabold text-[#e879f9]">.</span>
              </span>
            </Link>

            <div className="flex w-full flex-col items-center gap-4 text-center font-sans">
              {[...LEFT_LINKS, ...RIGHT_LINKS].map((item) => (
                <Link
                  key={item.label}
                  href={item.href}
                  onClick={() => setOpen(false)}
                  className="w-full py-1.5 text-center text-base font-medium tracking-wide text-white transition-all duration-200 hover:text-[#e879f9]"
                >
                  {item.label}
                </Link>
              ))}
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
