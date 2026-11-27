"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import PixelToggle from "@/components/PixelToggle";

export default function LandingPage() {
  const router = useRouter();
  const [toggled, setToggled] = useState(false);

  function handleLaunch(next: boolean) {
    setToggled(next);
    setTimeout(() => {
      router.push("/dashboard");
    }, 320);
  }

  return (
    <div className="flex h-full flex-col items-center justify-center overflow-hidden px-4 pb-16 text-center">
      <p className="micro-label mb-3 tracking-[0.2em] text-[#e879f9]">
        CLICK THE BUTTON TO ENTER DASHBOARD
      </p>

      {/* Hero Title with oversized PixelToggle in the middle */}
      <h1
        className="page-title flex flex-wrap items-center justify-center gap-6 leading-none"
        style={{ fontSize: "clamp(78px, 10vw, 132px)" }}
      >
        <span>FLAG</span>
        <PixelToggle
          checked={toggled}
          onCheckedChange={handleLaunch}
          width={200}
          aria-label="Toggle FlagTrace to enter dashboard"
        />
        <span className="accent-italic">TRACE</span>
      </h1>

      <p className="mx-auto mt-4 max-w-xl text-lg leading-snug text-[var(--muted)] sm:text-xl">
        Every Flagsmith change recorded, explained, and safely reversible.
      </p>
    </div>
  );
}
