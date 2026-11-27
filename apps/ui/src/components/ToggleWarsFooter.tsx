"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { FW, FH, drawGround, drawWater, drawClashBurst, drawFlags } from "./flagtrace-scene";

/**
 * Landscape + castles layer. Full-size on the landing page ("/"), and compact
 * on inner dashboard pages so tables and action buttons remain unobstructed.
 */
export function ToggleWarsFooter() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const pathname = usePathname();
  const isLanding = pathname === "/";

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.imageSmoothingEnabled = false;

    const layer = document.createElement("canvas");
    layer.width = FW;
    layer.height = FH;
    const lctx = layer.getContext("2d");
    if (!lctx) return;
    drawGround(lctx);

    const render = (t: number) => {
      ctx.clearRect(0, 0, FW, FH);
      ctx.drawImage(layer, 0, 0);
      drawWater(ctx, t);
      drawClashBurst(ctx);
      drawFlags(ctx, t);
    };

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      render(0);
      return;
    }

    let raf = 0;
    let last = 0;
    const t0 = performance.now();
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      if (document.hidden || now - last < 42) return; // ~24fps
      last = now;
      render((now - t0) / 1000);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);

  return (
    <canvas
      ref={canvasRef}
      width={FW}
      height={FH}
      aria-label="Toggle Wars FlagTrace pixel castle landscape"
      role="img"
      className={`pointer-events-none fixed inset-0 z-40 h-full w-full select-none object-cover object-bottom ${
        isLanding ? "" : "origin-bottom scale-y-[0.8]"
      }`}
      style={{ imageRendering: "pixelated" }}
    />
  );
}
