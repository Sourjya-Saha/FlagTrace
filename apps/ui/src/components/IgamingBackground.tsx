"use client";

import { useEffect, useRef } from "react";

const PARAMS = {
  cellSize: 7,
  coverage: 90,
  bgOpacity: 0.6,
  contrast: 1.15,
  tint: [14, 0, 206] as const, // #0e00ce
  tintOpacity: 0.69,
  vignetteIntensity: 0.38,
  animSpeed: 1.0,
  animIntensity: 0.6,
};

function cellHash(cx: number, cy: number): number {
  const n = Math.sin(cx * 127.1 + cy * 311.7) * 43758.5453123;
  return n - Math.floor(n);
}

function softLight(base: number, blend: number): number {
  const b = base / 255;
  const s = blend / 255;
  const res =
    s < 0.5
      ? b - (1 - 2 * s) * b * (1 - b)
      : b + (2 * s - 1) * ((b <= 0.25 ? ((16 * b - 12) * b + 4) * b : Math.sqrt(b)) - b);
  return Math.max(0, Math.min(255, res * 255));
}

function processColor(r: number, g: number, b: number): [number, number, number] {
  // Contrast 115% + subtle moody darkening while preserving neon highlights
  const f = PARAMS.contrast;
  let rr = Math.max(0, Math.min(255, (r * 0.86 - 128) * f + 128));
  let gg = Math.max(0, Math.min(255, (g * 0.86 - 128) * f + 128));
  let bb = Math.max(0, Math.min(255, (b * 0.92 - 128) * f + 128));

  // Soft-light #0e00ce at 69%
  const tr = softLight(rr, PARAMS.tint[0]);
  const tg = softLight(gg, PARAMS.tint[1]);
  const tb = softLight(bb, PARAMS.tint[2]);
  const to = PARAMS.tintOpacity;

  return [
    Math.round(rr * (1 - to) + tr * to),
    Math.round(gg * (1 - to) + tg * to),
    Math.round(bb * (1 - to) + tb * to),
  ];
}

/**
 * Generates a high-detail neon cyber-arcade architectural scene with clear
 * glowing light pillars, perspective floor, and magenta/blue/cyan/gold focal lights
 * so the 7px Lego brick sampling produces the unmistakable Igaming_final look.
 */
function buildSourceScene(w: number, h: number): HTMLCanvasElement {
  const src = document.createElement("canvas");
  src.width = w;
  src.height = h;
  const ctx = src.getContext("2d");
  if (!ctx) return src;

  // 1. Deep dark space base
  const sky = ctx.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, "#040212");
  sky.addColorStop(0.5, "#0d0636");
  sky.addColorStop(1, "#16083b");
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);

  // 2. Perspective neon floor glow
  const floor = ctx.createLinearGradient(0, h * 0.65, 0, h);
  floor.addColorStop(0, "rgba(61, 44, 141, 0)");
  floor.addColorStop(0.4, "rgba(168, 85, 247, 0.35)");
  floor.addColorStop(1, "rgba(232, 121, 249, 0.55)");
  ctx.fillStyle = floor;
  ctx.fillRect(0, h * 0.65, w, h * 0.35);

  // Perspective floor lines
  ctx.strokeStyle = "rgba(216, 180, 254, 0.35)";
  ctx.lineWidth = 2;
  const vx = w * 0.5;
  const vy = h * 0.35;
  for (let i = -8; i <= 8; i++) {
    ctx.beginPath();
    ctx.moveTo(vx + i * (w * 0.04), h * 0.62);
    ctx.lineTo(vx + i * (w * 0.16), h);
    ctx.stroke();
  }

  // 3. Ceiling neon laser lines
  ctx.strokeStyle = "rgba(232, 121, 249, 0.65)";
  ctx.lineWidth = 3;
  for (let i = 0; i < 6; i++) {
    const y = h * (0.04 + i * 0.045);
    ctx.beginPath();
    ctx.moveTo(0, y + 30);
    ctx.lineTo(w * 0.25, y);
    ctx.lineTo(w * 0.75, y);
    ctx.lineTo(w, y + 30);
    ctx.stroke();
  }

  // 4. Glowing vertical arcade / server pillars (left, center, right)
  const pillars = [
    { x: 0.12, w: 0.06, y: 0.32, h: 0.45, c1: "#2563eb", c2: "#e879f9" },
    { x: 0.28, w: 0.09, y: 0.24, h: 0.54, c1: "#38bdf8", c2: "#fbbf24" },
    { x: 0.45, w: 0.1, y: 0.22, h: 0.58, c1: "#e879f9", c2: "#38bdf8" },
    { x: 0.63, w: 0.09, y: 0.24, h: 0.54, c1: "#60a5fa", c2: "#f472b6" },
    { x: 0.82, w: 0.06, y: 0.32, h: 0.45, c1: "#818cf8", c2: "#22d3ee" },
  ];

  for (const p of pillars) {
    const px = w * p.x;
    const py = h * p.y;
    const pw = w * p.w;
    const ph = h * p.h;

    // Outer bloom
    const glow = ctx.createRadialGradient(
      px + pw * 0.5,
      py + ph * 0.5,
      pw * 0.1,
      px + pw * 0.5,
      py + ph * 0.5,
      pw * 1.9
    );
    glow.addColorStop(0, "rgba(56, 189, 248, 0.45)");
    glow.addColorStop(0.5, "rgba(232, 121, 249, 0.22)");
    glow.addColorStop(1, "rgba(14, 0, 206, 0)");
    ctx.fillStyle = glow;
    ctx.fillRect(px - pw * 1.5, py - ph * 0.2, pw * 4, ph * 1.4);

    // Pillar neon body
    const pg = ctx.createLinearGradient(px, py, px, py + ph);
    pg.addColorStop(0, p.c1);
    pg.addColorStop(0.5, p.c2);
    pg.addColorStop(1, p.c1);
    ctx.fillStyle = pg;
    ctx.fillRect(px, py, pw, ph);

    // Inner bright screen strips
    ctx.fillStyle = "rgba(255, 255, 255, 0.42)";
    ctx.fillRect(px + pw * 0.15, py + ph * 0.12, pw * 0.7, ph * 0.32);
    ctx.fillStyle = "rgba(15, 23, 42, 0.65)";
    ctx.fillRect(px + pw * 0.12, py + ph * 0.52, pw * 0.76, ph * 0.36);
  }

  // Top marquee arch
  const marquee = ctx.createLinearGradient(w * 0.22, h * 0.14, w * 0.78, h * 0.14);
  marquee.addColorStop(0, "#2563eb");
  marquee.addColorStop(0.5, "#e879f9");
  marquee.addColorStop(1, "#38bdf8");
  ctx.fillStyle = marquee;
  ctx.fillRect(w * 0.24, h * 0.14, w * 0.52, h * 0.08);

  return src;
}

export function IgamingBackground() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let rafId = 0;
    let width = 0;
    let height = 0;
    let cols = 0;
    let rows = 0;
    let sourceCanvas: HTMLCanvasElement | null = null;
    let brickCanvas: HTMLCanvasElement | null = null;
    let cellColors: Array<[number, number, number] | null> = [];
    let startTs = performance.now();
    let pausedAt: number | null = null;
    let pausedElapsed = 0;

    const rebuild = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = width;
      canvas.height = height;

      const cs = PARAMS.cellSize;
      cols = Math.ceil(width / cs);
      rows = Math.ceil(height / cs);

      sourceCanvas = buildSourceScene(width, height);
      const sctx = sourceCanvas.getContext("2d");
      if (!sctx) return;
      const img = sctx.getImageData(0, 0, width, height).data;

      // Pre-render static 3D Lego brick layer for high FPS
      brickCanvas = document.createElement("canvas");
      brickCanvas.width = width;
      brickCanvas.height = height;
      const bctx = brickCanvas.getContext("2d");
      if (!bctx) return;

      cellColors = new Array(cols * rows);
      const studR = Math.max(1.3, cs * 0.26);

      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const idx = r * cols + c;
          if (cellHash(c, r) * 100 > PARAMS.coverage) {
            cellColors[idx] = null;
            continue;
          }
          const px = Math.min(width - 1, Math.floor(c * cs + cs * 0.5));
          const py = Math.min(height - 1, Math.floor(r * cs + cs * 0.5));
          const off = (py * width + px) * 4;
          const [rr, gg, bb] = processColor(img[off], img[off + 1], img[off + 2]);
          cellColors[idx] = [rr, gg, bb];

          const x = c * cs;
          const y = r * cs;
          const s = cs - 1;

          // Brick fill
          bctx.fillStyle = `rgb(${rr},${gg},${bb})`;
          bctx.fillRect(x, y, s, s);

          // Top/left bevel highlight
          bctx.fillStyle = "rgba(255,255,255,0.22)";
          bctx.fillRect(x, y, s, 1);
          bctx.fillRect(x, y, 1, s);

          // Bottom/right bevel shadow
          bctx.fillStyle = "rgba(0,0,0,0.42)";
          bctx.fillRect(x, y + s - 1, s, 1);
          bctx.fillRect(x + s - 1, y, 1, s);

          // 3D circular Lego stud
          bctx.fillStyle = "rgba(0,0,0,0.28)";
          bctx.beginPath();
          bctx.arc(x + s * 0.5 + 0.5, y + s * 0.5 + 0.5, studR, 0, Math.PI * 2);
          bctx.fill();

          bctx.fillStyle = `rgb(${Math.min(255, rr + 24)},${Math.min(255, gg + 24)},${Math.min(255, bb + 28)})`;
          bctx.beginPath();
          bctx.arc(x + s * 0.5, y + s * 0.5, studR * 0.88, 0, Math.PI * 2);
          bctx.fill();
        }
      }
    };

    const drawFrame = (now: number) => {
      if (document.hidden) return;
      const t = ((now - startTs - pausedElapsed) / 1000) * PARAMS.animSpeed;
      const cs = PARAMS.cellSize;

      ctx.fillStyle = "#02010a";
      ctx.fillRect(0, 0, width, height);

      if (sourceCanvas) {
        ctx.save();
        ctx.globalAlpha = PARAMS.bgOpacity;
        ctx.drawImage(sourceCanvas, 0, 0);
        ctx.restore();
      }

      if (brickCanvas) {
        ctx.drawImage(brickCanvas, 0, 0);
      }

      // Shimmer overlay on subset of bricks per frame
      const studR = Math.max(1.3, cs * 0.24);
      for (let r = 0; r < rows; r += 2) {
        for (let c = (r % 4 === 0 ? 0 : 1); c < cols; c += 2) {
          const base = cellColors[r * cols + c];
          if (!base) continue;
          const wave = Math.sin(t * 2.8 + cellHash(c, r) * 6.28 + c * 0.12 + r * 0.09);
          if (wave > 0.55) {
            const alpha = (wave - 0.55) * 0.9 * PARAMS.animIntensity;
            ctx.fillStyle = `rgba(232, 121, 249, ${alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(c * cs + (cs - 1) * 0.5, r * cs + (cs - 1) * 0.5, studR, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }

      // Vignette (intensity 38)
      const grad = ctx.createRadialGradient(
        width * 0.5,
        height * 0.5,
        Math.min(width, height) * 0.28,
        width * 0.5,
        height * 0.5,
        Math.max(width, height) * 0.78
      );
      grad.addColorStop(0, "rgba(2, 1, 10, 0)");
      grad.addColorStop(1, `rgba(2, 1, 10, ${PARAMS.vignetteIntensity * 1.45})`);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, width, height);

      rafId = requestAnimationFrame(drawFrame);
    };

    const onVisibility = () => {
      if (document.hidden) {
        pausedAt = performance.now();
        cancelAnimationFrame(rafId);
      } else {
        if (pausedAt !== null) {
          pausedElapsed += performance.now() - pausedAt;
          pausedAt = null;
        }
        rafId = requestAnimationFrame(drawFrame);
      }
    };

    rebuild();
    window.addEventListener("resize", rebuild);
    document.addEventListener("visibilitychange", onVisibility);
    rafId = requestAnimationFrame(drawFrame);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", rebuild);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 h-full w-full"
    />
  );
}
