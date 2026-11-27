"use client";

import { useEffect, useRef } from "react";
import { FW, FH, drawBackdrop, drawStars } from "./flagtrace-scene";

/**
 * Fixed full-screen pixel-art backdrop (sky, moon, hall, banners, arcade cabinets).
 * Drop-in replacement for <IgamingBackground />.
 * Pair with <ToggleWarsFooter /> which draws the landscape + castles on the same grid.
 */
export function FlagTraceBackground() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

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
    drawBackdrop(lctx);

    const render = (t: number) => {
      ctx.drawImage(layer, 0, 0);
      drawStars(ctx, t);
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
      if (document.hidden || now - last < 66) return; // ~15fps is plenty for twinkling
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
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 h-full w-full select-none object-cover object-bottom"
      style={{ imageRendering: "pixelated" }}
    />
  );
}

// keeps existing imports working
export { FlagTraceBackground as IgamingBackground };
