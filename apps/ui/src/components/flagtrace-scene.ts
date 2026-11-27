/**
 * FlagTrace pixel-art scene (procedural, Canvas2D).
 *
 * Coordinate system: a "coarse" art grid of 418 x 235 cells (1 cell = 4px on a
 * 1672px-wide screen). Everything is rasterised into a 2x finer canvas (836 x 470)
 * so small details such as the arcade screen text can use half-cell pixels.
 *
 * Background and footer share this grid and are both displayed with
 * `object-cover object-bottom`, so they always line up.
 */

export type Pt = [number, number];

export const CW = 418;
export const CH = 235;
export const S = 2;
export const FW = CW * S;
export const FH = CH * S;

export const hash = (x: number, y: number) => {
  const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453123;
  return n - Math.floor(n);
};

const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v));

const interp = (pts: Pt[], x: number) => {
  if (x <= pts[0][0]) return pts[0][1];
  for (let i = 1; i < pts.length; i++) {
    if (x <= pts[i][0]) {
      const [x0, y0] = pts[i - 1];
      const [x1, y1] = pts[i];
      return y0 + ((y1 - y0) * (x - x0)) / (x1 - x0 || 1);
    }
  }
  return pts[pts.length - 1][1];
};

const OUT = "#0a0720";

/* ------------------------------------------------------------------ */
/* 5x7 pixel font for the arcade screens                              */
/* ------------------------------------------------------------------ */
const GLYPHS: Record<string, string[]> = {
  T: ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
  R: ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
  A: [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
  C: [".####", "#....", "#....", "#....", "#....", "#....", ".####"],
  K: ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
  N: ["#...#", "##..#", "#.#.#", "#.#.#", "#..##", "#...#", "#...#"],
  L: ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
  Y: ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
  Z: ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
  E: ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
  O: [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
  U: ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
  B: ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
  I: [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
  D: ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
  S: [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
  F: ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
  ".": [".....", ".....", ".....", ".....", ".....", "..##.", "..##."],
  ">": ["#....", ".#...", "..#..", "...#.", "..#..", ".#...", "#...."],
  _: [".....", ".....", ".....", ".....", ".....", ".....", "#####"],
};

/* ------------------------------------------------------------------ */
/* Painter helpers                                                    */
/* ------------------------------------------------------------------ */
function createPainter(ctx: CanvasRenderingContext2D) {
  ctx.imageSmoothingEnabled = false;

  /** coarse-grid rect */
  const P = (x: number, y: number, w: number, h: number, c: string) => {
    ctx.fillStyle = c;
    ctx.fillRect(Math.round(x) * S, Math.round(y) * S, Math.round(w) * S, Math.round(h) * S);
  };

  const poly = (pts: Pt[], c: string) => {
    let minY = Infinity;
    let maxY = -Infinity;
    for (const p of pts) {
      minY = Math.min(minY, p[1]);
      maxY = Math.max(maxY, p[1]);
    }
    for (let y = Math.floor(minY); y <= Math.ceil(maxY); y++) {
      const xs: number[] = [];
      const yc = y + 0.5;
      for (let i = 0; i < pts.length; i++) {
        const [x0, y0] = pts[i];
        const [x1, y1] = pts[(i + 1) % pts.length];
        if ((y0 <= yc && y1 > yc) || (y1 <= yc && y0 > yc)) {
          xs.push(x0 + ((yc - y0) * (x1 - x0)) / (y1 - y0));
        }
      }
      xs.sort((a, b) => a - b);
      for (let k = 0; k + 1 < xs.length; k += 2) {
        const a = Math.round(xs[k]);
        const b = Math.round(xs[k + 1]);
        if (b > a) P(a, y, b - a, 1, c);
      }
    }
  };

  const line = (x0: number, y0: number, x1: number, y1: number, c: string, t = 1) => {
    const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0)) || 1;
    for (let i = 0; i <= n; i++) P(x0 + ((x1 - x0) * i) / n, y0 + ((y1 - y0) * i) / n, t, t, c);
  };

  /** union of circles, coloured by "depth below the top edge" */
  const cluster = (
    circles: [number, number, number][],
    colorFn: (depth: number, x: number, y: number) => string | null,
    clipY = CH,
  ) => {
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    let y1 = -Infinity;
    for (const [cx, cy, r] of circles) {
      x0 = Math.min(x0, Math.floor(cx - r));
      y0 = Math.min(y0, Math.floor(cy - r));
      x1 = Math.max(x1, Math.ceil(cx + r));
      y1 = Math.max(y1, Math.ceil(cy + r));
    }
    const w = x1 - x0 + 1;
    const h = y1 - y0 + 1;
    const m = new Uint8Array(w * h);
    for (const [cx, cy, r] of circles) {
      for (let y = Math.floor(cy - r); y <= Math.ceil(cy + r); y++) {
        for (let x = Math.floor(cx - r); x <= Math.ceil(cx + r); x++) {
          if (Math.hypot(x - cx, (y - cy) * 1.08) <= r + 0.2) m[(y - y0) * w + (x - x0)] = 1;
        }
      }
    }
    for (let x = x0; x <= x1; x++) {
      let depth = 0;
      for (let y = y0; y <= y1; y++) {
        if (m[(y - y0) * w + (x - x0)]) {
          const c = colorFn(depth, x, y);
          if (c && y < clipY && x >= 0 && x < CW && y >= 0) P(x, y, 1, 1, c);
          depth++;
        } else depth = 0;
      }
    }
  };

  const ridge = (pts: Pt[], base: string, hi: string | null, bottom: number, outline?: string) => {
    let prev = Math.round(interp(pts, pts[0][0]));
    for (let x = pts[0][0]; x <= pts[pts.length - 1][0]; x++) {
      const y = Math.round(interp(pts, x));
      P(x, y, 1, bottom - y, base);
      if (hi) {
        if ((x + y) % 2 === 0) P(x, y, 1, 1, hi);
        if ((x + y) % 4 === 0) P(x, y + 1, 1, 1, hi);
      }
      if (outline) P(x, Math.min(y, prev) - 1, 1, Math.abs(y - prev) + 1, outline);
      prev = y;
    }
  };

  const pine = (cx: number, top: number, h: number, c: string, hi?: string) => {
    for (let r = 0; r < h; r++) {
      const half = Math.floor(r / 2.2);
      P(cx - half, top + r, half * 2 + 1, 1, c);
      if (hi && r % 3 === 1) P(cx - half, top + r, 1, 1, hi);
    }
  };

  const text = (s: string, x: number, y: number, color: string, slope: number) => {
    ctx.save();
    ctx.shadowColor = color;
    ctx.shadowBlur = 5;
    ctx.fillStyle = color;
    let cx = x;
    for (const ch of s) {
      const g = GLYPHS[ch];
      if (g) {
        for (let r = 0; r < 7; r++) {
          for (let c = 0; c < 5; c++) {
            if (g[r][c] !== "#") continue;
            const sh = (cx - x + c) * slope;
            const t0 = Math.round(y + r * 1.5 + sh);
            const t1 = Math.round(y + (r + 1) * 1.5 + sh);
            ctx.fillRect(Math.round(cx + c), t0, 1, Math.max(1, t1 - t0));
          }
        }
      }
      cx += 6;
    }
    ctx.restore();
  };

  const glow = (cx: number, cy: number, r: number, col: string) => {
    const rg = ctx.createRadialGradient(cx * S, cy * S, 0, cx * S, cy * S, r * S);
    rg.addColorStop(0, col);
    rg.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = rg;
    ctx.fillRect(0, 0, FW, FH);
  };

  return { P, poly, line, cluster, ridge, pine, text, glow };
}

/* ------------------------------------------------------------------ */
/* Stars (shared between static + twinkle layers)                     */
/* ------------------------------------------------------------------ */
export const STARS = Array.from({ length: 34 }, (_, i) => ({
  x: Math.floor(hash(i, 1.7) * CW),
  y: Math.floor(hash(i, 9.3) * 54),
  ph: hash(i, 4.1) * 6.28,
  warm: hash(i, 7.7) > 0.93,
})).filter((s) => !(Math.hypot(s.x - 329, s.y - 19) < 27));

export function drawStars(ctx: CanvasRenderingContext2D, t: number) {
  ctx.imageSmoothingEnabled = false;
  for (const s of STARS) {
    const a = 0.12 + 0.5 * Math.max(0, Math.sin(t * 1.6 + s.ph));
    ctx.fillStyle = s.warm ? `rgba(253,186,116,${a.toFixed(2)})` : `rgba(196,181,253,${a.toFixed(2)})`;
    ctx.fillRect(s.x * S, s.y * S, S, S);
  }
}

/* ------------------------------------------------------------------ */
/* BACKDROP (sky, moon, hall, banners, arcade cabinets, ghosts)       */
/* ------------------------------------------------------------------ */
export function drawBackdrop(ctx: CanvasRenderingContext2D) {
  const { P, poly, line, cluster, ridge, text, glow } = createPainter(ctx);

  // --- base gradient + ambient glows
  const g = ctx.createLinearGradient(0, 0, 0, FH);
  g.addColorStop(0, "#07031c");
  g.addColorStop(0.35, "#050210");
  g.addColorStop(0.75, "#06031a");
  g.addColorStop(1, "#0d0630");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, FW, FH);
  glow(20, 135, 85, "rgba(72,36,190,0.30)");
  glow(402, 135, 85, "rgba(200,90,20,0.22)");
  glow(329, 20, 75, "rgba(110,70,240,0.34)");
  glow(209, 235, 120, "rgba(120,40,200,0.22)");

  // --- checker (top-left)
  for (let cy = 0; cy < 4; cy++) {
    for (let cx = 0; cx < 5; cx++) {
      if ((cx + cy) % 2 === 0 && cx + cy < 5) P(cx * 7, cy * 7, 7, 7, cx + cy > 3 ? "#150d3e" : "#1f1458");
    }
  }

  // --- faint ghost structures in the centre (dotted)
  const dotted = (pts: Pt[], c: string) => {
    ctx.save();
    // draw poly then punch every other pixel via a checker mask
    const off = document.createElement("canvas");
    off.width = FW;
    off.height = FH;
    const octx = off.getContext("2d")!;
    const p2 = createPainter(octx);
    p2.poly(pts, c);
    const img = octx.getImageData(0, 0, FW, FH);
    for (let y = 0; y < FH; y++) {
      for (let x = 0; x < FW; x++) {
        const cxx = Math.floor(x / S);
        const cyy = Math.floor(y / S);
        if ((cxx + cyy) % 2 === 1) img.data[(y * FW + x) * 4 + 3] = 0;
      }
    }
    octx.putImageData(img, 0, 0);
    ctx.drawImage(off, 0, 0);
    ctx.restore();
  };
  // ghost flag + pole
  dotted([[300, 74], [302, 74], [302, 136], [300, 136]], "#1a1050");
  dotted([[302, 84], [356, 100], [346, 108], [302, 112]], "#17104a");
  // ghost mountains
  dotted([[292, 150], [318, 140], [350, 168], [350, 196], [292, 196]], "#0f0a38");
  dotted([[128, 170], [160, 156], [196, 176], [196, 196], [128, 196]], "#0d0832");
  // ghost stairs
  for (const [y, x0, x1] of [[137, 86, 130], [142, 90, 128], [147, 96, 126]] as [number, number, number][]) {
    for (let x = x0; x < x1; x += 2) P(x, y, 1, 1, "#1d1360");
  }
  dotted([[56, 86], [68, 80], [78, 96], [64, 108]], "#120a3a");
  dotted([[170, 70], [178, 70], [182, 78], [174, 86], [166, 78]], "#120a3a");

  // --- far haze mountains
  ridge(
    [[70, 190], [100, 178], [130, 168], [150, 176], [175, 186], [209, 192], [250, 184], [290, 170], [330, 160], [360, 176], [418, 188]],
    "#0a0530",
    "#100a42",
    200,
  );

  // --- clouds
  const cloudPal = (a: string, b: string, c: string, d: string) => (depth: number, x: number, y: number) => {
    const n = hash(x, y);
    if (depth < 1) return a;
    if (depth < 3) return n > 0.45 ? b : a;
    if (depth < 6) return n > 0.5 ? c : b;
    return n > 0.7 ? c : d;
  };
  // left (dim)
  cluster(
    [[88, 46, 8], [98, 38, 11], [112, 33, 13], [126, 38, 11], [138, 44, 9], [118, 46, 12], [150, 49, 6], [76, 50, 7]],
    cloudPal("#2b1d78", "#1f1560", "#171050", "#0f0a38"),
    58,
  );
  // right (brighter, behind and in front of moon)
  cluster(
    [[276, 50, 8], [288, 44, 10], [300, 38, 10], [314, 44, 9], [330, 46, 11], [346, 40, 13], [362, 36, 11], [376, 44, 10], [388, 50, 8], [350, 50, 12], [318, 52, 10]],
    cloudPal("#5a42c8", "#3a2896", "#2a1c78", "#190f54"),
    58,
  );

  // --- moon (drawn before front clouds below)
  {
    const mx = 329.5;
    const my = 19;
    const mr = 23;
    glow(mx, my, 48, "rgba(120,90,255,0.35)");
    const craters: [number, number, number][] = [[-9, -7, 5], [6, -11, 4], [4, 8, 6], [-13, 6, 3], [11, 2, 3.5], [-3, -1, 3]];
    const pal = ["#1d1150", "#2f1d85", "#4733b2", "#6650d6", "#8c78ee"];
    for (let y = 0; y <= Math.ceil(my + mr); y++) {
      for (let x = Math.floor(mx - mr); x <= Math.ceil(mx + mr); x++) {
        const dx = x - mx;
        const dy = y - my;
        const d = Math.hypot(dx, dy);
        if (d > mr) continue;
        let l = 0.5 - (dx * 0.55 + dy * 0.75) / (mr * 1.35);
        let cr = 0;
        for (const [cx, cy, r] of craters) {
          const cd = Math.hypot(dx - cx, dy - cy);
          if (cd < r) cr = Math.max(cr, 1 - cd / r);
        }
        l = clamp(l * 0.95 + hash(x, y) * 0.16 - cr * 0.24);
        P(x, y, 1, 1, pal[clamp(Math.floor(l * 5), 0, 4)]);
      }
    }
  }
  // front clouds overlapping moon bottom
  cluster(
    [[318, 52, 7], [332, 48, 9], [346, 52, 8], [358, 47, 7]],
    cloudPal("#6a52d8", "#4a36ae", "#33238a", "#1f1360"),
    60,
  );

  // --- stars (static dim)
  for (const s of STARS) P(s.x, s.y, 1, 1, s.warm ? "#4a3226" : "#2f2570");

  // --- faint laser lines
  for (const [x0, x1, y, c] of [[82, 122, 8, "#3a2490"], [107, 167, 16, "#6d3fc8"], [140, 190, 12, "#1e1260"]] as [number, number, number, string][]) {
    for (let x = x0; x < x1; x++) if (x % 5 !== 3) P(x, y, 1, 1, c);
  }

  // --- shooting stars
  {
    const trail = (x0: number, y0: number, x1: number, y1: number, tail: string, head: string) => {
      const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0));
      for (let i = 0; i <= n; i++) {
        const k = i / n;
        const x = x0 + (x1 - x0) * k;
        const y = y0 + (y1 - y0) * k;
        const a = Math.pow(k, 1.4);
        ctx.fillStyle = k > 0.9 ? head : tail;
        ctx.globalAlpha = 0.15 + a * 0.85;
        ctx.fillRect(Math.round(x) * S, Math.round(y) * S, S * (k > 0.8 ? 2 : 1), S);
      }
      ctx.globalAlpha = 1;
    };
    trail(237, 0, 284, 22, "#7c3aed", "#f0abfc");
    trail(418, 2, 382, 19, "#ea580c", "#fde68a");
    // orange sparkle
    P(371, 8, 1, 3, "#fb923c");
    P(370, 9, 3, 1, "#fb923c");
    P(371, 9, 1, 1, "#fde68a");
  }

  // --- hall arch
  {
    const arch: Pt[] = [[0, 25], [15, 34], [30, 42], [45, 51], [62, 55], [90, 57], [330, 57], [356, 54], [366, 48], [375, 40], [390, 30], [405, 22], [418, 16]];
    for (let x = 0; x < CW; x++) {
      const y = Math.round(interp(arch, x));
      const edge = x < 70 ? 1 : x > 352 ? 1 : 0.35;
      const warm = x > 392;
      if (x < 70 || x > 352) P(x, y + 2, 1, 36, "#0a0528");
      P(x, y, 1, 1, warm ? "#c2570c" : edge === 1 ? "#5a40c8" : "#2a1c70");
      P(x, y + 1, 1, 1, warm ? "#7a3a0c" : edge === 1 ? "#33229a" : "#170f4a");
      if (x < 66 || x > 356) P(x, y + 4, 1, 1, "#1a1060");
    }
    // vertical panel dividers in the corners
    for (const [x, y0, y1] of [[8, 38, 78], [18, 40, 78], [61, 54, 90], [397, 28, 70], [408, 22, 70], [358, 52, 90]] as [number, number, number][]) {
      for (let y = y0; y < y1; y++) if (y % 3 !== 2) P(x, y, 1, 1, "#150d46");
    }
  }

  // --- banners
  const banner = (x: number, y: number, w: number, h: number, edge: string, fill: string, ic: string, star: boolean) => {
    const tip = Math.round(w * 0.5);
    const pts: Pt[] = [[x, y], [x + w, y], [x + w, y + h - tip], [x + w / 2, y + h], [x, y + h - tip]];
    poly(pts, fill);
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i];
      const b = pts[(i + 1) % pts.length];
      if (i === 0) continue;
      line(a[0], a[1], b[0], b[1], edge);
    }
    P(x - 1, y - 1, w + 2, 1, edge);
    // flag icon
    const cx = x + Math.round(w / 2) - 3;
    P(cx, y + 8, 1, 12, ic);
    poly([[cx + 1, y + 8], [cx + 8, y + 11], [cx + 1, y + 14]], ic);
    if (star) {
      const sx = x + Math.round(w / 2);
      const sy = y + h - 12;
      P(sx, sy - 3, 1, 7, ic);
      P(sx - 3, sy, 7, 1, ic);
    } else {
      const sx = x + Math.round(w / 2);
      P(sx - 2, y + h - 17, 5, 1, ic);
      P(sx - 1, y + h - 16, 3, 1, ic);
      P(sx, y + h - 15, 1, 1, ic);
    }
  };
  banner(22, 47, 18, 36, "#5b43d0", "#150c48", "#8f74f4", false);
  banner(47, 57, 12, 34, "#2c1f80", "#0c0634", "#35258e", false);
  banner(376, 42, 20, 44, "#f59e0b", "#1e0d06", "#f59e0b", true);
  banner(358, 55, 12, 32, "#6a4318", "#10060a", "#7a4c1a", false);
  banner(404, 40, 12, 38, "#4a2c18", "#0e0608", "#5a3a1a", false);

  // --- arcade cabinets
  const cabinet = (left: boolean) => {
    const m = (p: Pt): Pt => (left ? p : [CW - p[0], p[1]]);
    const pl = (pts: Pt[], c: string) => poly(pts.map(m), c);
    const ln = (a: Pt, b: Pt, c: string) => {
      const A = m(a);
      const B = m(b);
      line(A[0], A[1], B[0], B[1], c);
    };
    const dot = (p: Pt, w: number, h: number, c: string) => {
      const A = m(p);
      P(left ? A[0] : A[0] - w + 1, A[1], w, h, c);
    };
    const C = left
      ? { edge: "#7c3aed", hi: "#a78bfa", body: "#0d0730", body2: "#1b1164", screen: "#070320", glow: "#120a48", b1: "#ec4899", b2: "#22d3ee", b3: "#a78bfa" }
      : { edge: "#f59e0b", hi: "#fcd34d", body: "#170a0a", body2: "#3c1c0a", screen: "#0d0504", glow: "#2c1306", b1: "#fbbf24", b2: "#fb923c", b3: "#fde047" };

    // pedestal / lower body
    pl([[26, 150], [69, 152], [69, 205], [30, 205]], C.body);
    ln([30, 162], [30, 205], left ? "#22157a" : "#4a2410");
    ln([69, 156], [69, 205], left ? "#22157a" : "#4a2410");
    // side silhouette
    pl([[0, 96], [8, 99], [19, 137], [30, 150], [69, 152], [70, 161], [34, 163], [30, 205], [0, 205]], C.body);
    ln([8, 99], [19, 137], C.edge);
    // marquee
    pl([[1, 83], [12, 84], [47, 96], [47, 104], [8, 99], [1, 96]], C.body2);
    ln([1, 83], [12, 84], C.hi);
    ln([12, 84], [47, 96], C.hi);
    ln([47, 96], [47, 104], C.edge);
    pl([[6, 88], [14, 89], [40, 98], [40, 100], [8, 94]], left ? "#6d4fd4" : "#c97a1a");
    // bezel + screen
    pl([[8, 99], [47, 104], [52, 142], [18, 137]], C.body2);
    ln([8, 99], [47, 104], C.edge);
    ln([47, 104], [52, 142], C.edge);
    ln([52, 142], [18, 137], C.edge);
    ln([18, 137], [8, 99], C.edge);
    pl([[11, 102], [44, 107], [48, 139], [21, 135]], C.screen);
    pl([[14, 106], [42, 110], [45, 134], [24, 131]], C.glow);
    // control panel
    pl([[18, 138], [52, 142], [70, 150], [30, 148]], left ? "#3a2a9a" : "#6a3a12");
    ln([18, 138], [52, 142], C.hi);
    ln([52, 142], [70, 150], C.edge);
    pl([[30, 148], [70, 150], [70, 158], [32, 156]], C.body2);
    ln([30, 148], [70, 150], C.edge);
    ln([32, 156], [70, 158], C.edge);
    [[38, 144, C.b1], [42, 145, C.b2], [46, 146, C.b3], [50, 147, C.b1], [54, 148, C.b2], [58, 149, C.b3]].forEach(([x, y, c]) =>
      dot([x as number, y as number], 2, 1, c as string),
    );
    // joystick
    ln([33, 138], [33, 143], C.hi);
    dot([32, 135], 3, 3, C.b3);
    dot([33, 134], 1, 1, "#ffffff");
    // vent
    pl([[32, 160], [68, 162], [68, 168], [32, 166]], C.body2);
    ln([32, 160], [68, 162], C.edge);
  };
  cabinet(true);
  cabinet(false);

  // screen text (fine grid)
  text("TRACK.", 32, 211, "#7dd3fc", 0.17);
  text("ANALYZE.", 35, 226, "#7dd3fc", 0.17);
  text("ROLLOUT.", 38, 241, "#7dd3fc", 0.17);
  text(">_", 45, 256, "#a5b4fc", 0.17);
  text("BUILD", 764, 221, "#fbbf24", -0.2);
  text("BETTER.", 760, 236, "#fbbf24", -0.2);
  text("SAFER.", 757, 250, "#fbbf24", -0.2);
  text(">_", 755, 264, "#fdba74", -0.2);

  // --- dot-matrix overlay (gives the dim areas their LED-grid texture)
  ctx.fillStyle = "rgba(0,0,0,0.20)";
  for (let y = 1; y < FH; y += 2) ctx.fillRect(0, y, FW, 1);
  ctx.fillStyle = "rgba(0,0,0,0.12)";
  for (let x = 1; x < FW; x += 2) ctx.fillRect(x, 0, 1, FH);
}

/* ------------------------------------------------------------------ */
/* GROUND (mountains, water, forest, platforms, castles)              */
/* ------------------------------------------------------------------ */
type CastlePal = { main: string; light: string; brick: string; win: string; flag: string; flagHi: string; flagDk: string; pole: string };

const PURPLE: CastlePal = { main: "#6a58df", light: "#9484f6", brick: "#5140c2", win: "#2a1d7a", flag: "#8b46f0", flagHi: "#c4a0ff", flagDk: "#5b21b6", pole: "#c9c1ff" };
const AMBER: CastlePal = { main: "#e8a03a", light: "#fad27a", brick: "#bf7a1c", win: "#6e3a0a", flag: "#f59e0b", flagHi: "#fde68a", flagDk: "#c2570c", pole: "#fde8a8" };

const GROUND_Y = 220;

export function drawGround(ctx: CanvasRenderingContext2D) {
  const { P, poly, line, cluster, ridge, pine, glow } = createPainter(ctx);

  // --- distant mountains
  ridge(
    [[110, 206], [122, 197], [132, 191], [142, 197], [152, 203], [162, 201], [170, 195], [177, 189], [186, 196], [196, 203], [208, 208], [214, 214]],
    "#2d1d80",
    "#4a36b8",
    GROUND_Y,
    OUT,
  );
  ridge([[96, 214], [112, 208], [128, 206], [150, 210], [172, 207], [196, 211], [214, 216]], "#1d1262", "#33239a", GROUND_Y);
  ridge(
    [[214, 214], [226, 208], [238, 202], [246, 200], [250, 198], [256, 202], [266, 207], [276, 210], [286, 213], [296, 216]],
    "#6a3410",
    "#a85a1c",
    GROUND_Y,
    "#1a0a04",
  );
  ridge([[214, 218], [230, 213], [250, 211], [270, 214], [296, 218]], "#4a2408", "#7c3a10", GROUND_Y);

  // pines
  for (const [x, t, h] of [[119, 208, 9], [125, 205, 11], [131, 209, 8], [180, 205, 9], [188, 207, 8]] as [number, number, number][]) {
    pine(x, t, h, "#1a1058", "#3a2a9a");
  }
  for (const [x, t, h, c, hi] of [
    [302, 203, 15, "#f59e0b", "#fcd34d"], [309, 207, 12, "#d97706", "#fbbf24"], [296, 210, 9, "#b45309", "#f59e0b"],
  ] as [number, number, number, string, string][]) {
    pine(x, t, h, c, hi);
  }

  // --- stone platforms
  const platform = (x0: number, x1: number, top: string, face: string, brick: string, shade: string) => {
    P(x0, GROUND_Y, x1 - x0, CH - GROUND_Y, face);
    P(x0, GROUND_Y, x1 - x0, 2, top);
    P(x0, GROUND_Y + 2, x1 - x0, 1, shade);
    for (let y = GROUND_Y + 4, r = 0; y < CH; y += 4, r++) {
      P(x0, y, x1 - x0, 1, brick);
      for (let x = x0 + (r % 2) * 5; x < x1; x += 10) P(x, y + 1, 1, 3, brick);
    }
  };
  platform(0, 131, "#8d7af2", "#3a2a9a", "#2a1c78", "#5a46d0");
  platform(292, CW, "#f6b445", "#a85a12", "#7e420c", "#d98a24");

  // --- forest masses
  const purple = (depth: number, x: number, y: number) => {
    const n = hash(x, y);
    if (depth < 1) return n > 0.4 ? "#9a84f5" : "#6f55dd";
    if (depth < 3) return n > 0.5 ? "#6f55dd" : "#5a40c4";
    if (depth < 7) return n > 0.65 ? "#5a40c4" : n > 0.2 ? "#3f2aa0" : "#2f1e82";
    return n > 0.75 ? "#3f2aa0" : "#24166a";
  };
  const amber = (depth: number, x: number, y: number) => {
    const n = hash(x, y);
    if (depth < 1) return n > 0.4 ? "#fcd34d" : "#f59e0b";
    if (depth < 3) return n > 0.5 ? "#f59e0b" : "#ea6a0c";
    if (depth < 7) return n > 0.65 ? "#ea6a0c" : n > 0.2 ? "#b4410c" : "#8a2f0a";
    return n > 0.75 ? "#b4410c" : "#5a1c08";
  };
  cluster([[6, 171, 12], [20, 178, 14], [34, 187, 11], [8, 193, 15], [26, 198, 14], [44, 206, 10], [4, 211, 12], [18, 211, 10], [50, 214, 8]], purple, GROUND_Y);
  cluster([[116, 212, 5], [124, 214, 6], [108, 216, 5]], purple, GROUND_Y);
  cluster([[411, 175, 13], [398, 185, 13], [388, 196, 11], [409, 200, 15], [392, 208, 11], [378, 213, 8], [414, 213, 9], [402, 216, 10]], amber, GROUND_Y);
  cluster([[372, 214, 6], [366, 217, 5]], amber, GROUND_Y);

  // --- castles
  const kit = (pal: CastlePal) => {
    const block = (x: number, y: number, w: number, h: number) => {
      P(x, y, w, h, OUT);
      P(x + 1, y + 1, w - 2, h - 1, pal.main);
      P(x + 1, y + 1, 1, h - 1, pal.light);
      for (let by = y + 4, r = 0; by < y + h - 1; by += 4, r++) {
        P(x + 1, by, w - 2, 1, pal.brick);
        for (let jx = x + 3 + (r % 2) * 3; jx < x + w - 1; jx += 5) P(jx, by + 1, 1, 3, pal.brick);
      }
    };
    const merlons = (x: number, y: number, w: number) => {
      const mw = 4;
      const n = Math.max(2, Math.round((w + 1) / 5));
      const sp = (w - mw) / (n - 1);
      for (let i = 0; i < n; i++) {
        const mx = Math.round(x + i * sp);
        P(mx, y - 3, mw, 4, OUT);
        P(mx + 1, y - 2, mw - 2, 3, pal.main);
        P(mx + 1, y - 2, 1, 2, pal.light);
      }
    };
    const win = (x: number, y: number) => {
      P(x, y, 3, 5, OUT);
      P(x + 1, y + 1, 1, 3, pal.win);
    };
    const gate = (x: number, y: number, w: number) => {
      P(x, y + 2, w, GROUND_Y - y - 2, OUT);
      P(x + 1, y, w - 2, 2, OUT);
      P(x + 2, y - 1, w - 4, 1, OUT);
    };
    return { block, merlons, win, gate };
  };

  const L = kit(PURPLE);
  // left castle
  L.block(34, 209, 13, 11);
  L.merlons(34, 209, 13);
  L.block(47, 186, 14, 34);
  L.merlons(47, 186, 14);
  L.win(52, 196);
  L.block(61, 198, 16, 22);
  L.merlons(61, 198, 16);
  L.gate(64, 207, 10);
  L.block(77, 184, 16, 36);
  L.merlons(77, 184, 16);
  L.win(83, 195);
  L.block(93, 205, 9, 15);
  L.merlons(93, 205, 9);
  L.block(102, 196, 12, 24);
  L.merlons(102, 196, 12);
  L.win(106, 206);

  const R = kit(AMBER);
  // right castle
  R.block(312, 196, 12, 24);
  R.merlons(312, 196, 12);
  R.win(316, 206);
  R.block(324, 207, 7, 13);
  R.merlons(324, 207, 7);
  R.block(330, 186, 16, 34);
  R.merlons(330, 186, 16);
  R.win(336, 197);
  R.block(346, 198, 19, 22);
  R.merlons(346, 198, 19);
  R.gate(350, 207, 10);
  R.block(365, 185, 15, 35);
  R.merlons(365, 185, 15);
  R.win(370, 196);
  R.block(380, 210, 11, 10);
  R.merlons(380, 210, 11);

  // lower rim that hides castle bases
  P(0, GROUND_Y, 131, 1, "#8d7af2");
  P(292, GROUND_Y, CW - 292, 1, "#f6b445");
}

/* ------------------------------------------------------------------ */
/* Animated ground layer: water shimmer + waving flags                */
/* ------------------------------------------------------------------ */
export function drawClashBurst(ctx: CanvasRenderingContext2D) {
  const { P } = createPainter(ctx);
  const cx = 212;
  const cy = 217;
  const W = 44;
  const H = 40;
  const ox = Math.floor(W / 2);
  const oy = Math.floor(H / 2);

  const outerPoly: [number, number][] = [
    [cx - 1, cy - 6],
    [cx + 3, cy - 4],
    [cx + 12, cy - 16],
    [cx + 7, cy - 5],
    [cx + 10, cy - 5],
    [cx + 7, cy - 2],
    [cx + 18, cy - 2],
    [cx + 8, cy + 2],
    [cx + 10, cy + 10],
    [cx + 4, cy + 5],
    [cx + 3, cy + 12],
    [cx - 1, cy + 6],
    [cx - 11, cy + 16],
    [cx - 5, cy + 4],
    [cx - 11, cy + 5],
    [cx - 6, cy + 1],
    [cx - 15, cy - 5],
    [cx - 6, cy - 3],
    [cx - 7, cy - 9],
    [cx - 2, cy - 4],
  ];

  const scalePoly = (pts: [number, number][], s: number): [number, number][] =>
    pts.map(([x, y]) => [cx + (x - cx) * s, cy + (y - cy) * s]);

  const yellowPoly = scalePoly(outerPoly, 0.72);
  const whitePoly = scalePoly(outerPoly, 0.42);

  const inPoly = (px: number, py: number, pts: [number, number][]) => {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i];
      const [xj, yj] = pts[j];
      if ((yi > py) !== (yj > py) && px < ((xj - xi) * (py - yi)) / (yj - yi + 1e-9) + xi) {
        inside = !inside;
      }
    }
    return inside;
  };

  // 0 = empty, 1 = orange, 2 = yellow, 3 = white
  const grid = Array.from({ length: H }, () => new Uint8Array(W));
  for (let gy = 0; gy < H; gy++) {
    for (let gx = 0; gx < W; gx++) {
      const px = cx - ox + gx + 0.5;
      const py = cy - oy + gy + 0.5;
      if (inPoly(px, py, whitePoly)) grid[gy][gx] = 3;
      else if (inPoly(px, py, yellowPoly)) grid[gy][gx] = 2;
      else if (inPoly(px, py, outerPoly)) grid[gy][gx] = 1;
    }
  }

  const OUTLINE_COL = "#240d04";
  const COLORS = ["", "#ea781e", "#fde047", "#ffffff"];

  // Draw 1px dark pixel outline around filled cells, then fill cells
  for (let gy = 0; gy < H; gy++) {
    for (let gx = 0; gx < W; gx++) {
      if (grid[gy][gx] !== 0) continue;
      const hasNeighbor =
        (gy > 0 && grid[gy - 1][gx] !== 0) ||
        (gy < H - 1 && grid[gy + 1][gx] !== 0) ||
        (gx > 0 && grid[gy][gx - 1] !== 0) ||
        (gx < W - 1 && grid[gy][gx + 1] !== 0);
      if (hasNeighbor) P(cx - ox + gx, cy - oy + gy, 1, 1, OUTLINE_COL);
    }
  }
  for (let gy = 0; gy < H; gy++) {
    for (let gx = 0; gx < W; gx++) {
      const v = grid[gy][gx];
      if (v > 0) P(cx - ox + gx, cy - oy + gy, 1, 1, COLORS[v]);
    }
  }

  // Floating outlined pixel sparks around the burst
  const sparks: [number, number, number, string][] = [
    [cx - 2, cy - 11, 2, "#fde047"],
    [cx + 0, cy - 9, 1, "#fde047"],
    [cx + 12, cy - 6, 2, "#fde047"],
    [cx + 11, cy - 4, 1, "#fde047"],
    [cx + 12, cy + 5, 2, "#ea781e"],
    [cx + 14, cy + 7, 1, "#ea781e"],
    [cx - 1, cy + 10, 2, "#fde047"],
    [cx - 2, cy + 12, 1, "#fde047"],
    [cx - 12, cy + 2, 1, "#fde047"],
    [cx - 14, cy + 3, 2, "#ea781e"],
  ];
  for (const [sx, sy, sz, col] of sparks) {
    P(sx - 1, sy - 1, sz + 2, sz + 2, OUTLINE_COL);
    P(sx, sy, sz, sz, col);
  }
}

export function drawFlags(ctx: CanvasRenderingContext2D, t: number) {
  const { P } = createPainter(ctx);
  const flag = (poleX: number, topY: number, dir: 1 | -1, pal: CastlePal) => {
    // pole + ball
    P(poleX - 1, topY - 1, 3, 20, OUT);
    P(poleX, topY, 1, 18, pal.pole);
    P(poleX - 2, topY - 5, 5, 5, OUT);
    P(poleX - 1, topY - 4, 3, 3, pal.flagHi);
    // pennant
    const len = 17;
    for (let i = 1; i <= len; i++) {
      const wave = Math.round(Math.sin(i * 0.5 - t * 4) * 1.3 * (i / len + 0.3));
      const top = topY + 1 + Math.round(i * 0.18) + wave;
      const bot = topY + 9 - Math.round(i * 0.38) + wave;
      const x = poleX + i * dir + (dir === 1 ? 0 : 0);
      if (bot <= top) continue;
      P(x, top - 1, 1, 1, OUT);
      P(x, bot, 1, 1, OUT);
      P(x, top, 1, bot - top, pal.flag);
      P(x, top, 1, 1, pal.flagHi);
      if (bot - top > 2) P(x, bot - 1, 1, 1, pal.flagDk);
      if (i % 3 === 0) P(x, top + 1, 1, 1, pal.flagHi);
    }
  };
  flag(84, 167, 1, PURPLE);
  flag(334, 171, 1, AMBER);
}

export function drawWater(ctx: CanvasRenderingContext2D, t: number) {
  const { P } = createPainter(ctx);
  P(131, GROUND_Y, 161, CH - GROUND_Y, "#080320");
  for (let y = GROUND_Y + 1; y < CH; y++) {
    const dy = (y - GROUND_Y) / (CH - GROUND_Y);
    for (let x = 131; x < 292; x++) {
      const k = Math.max(0, 1 - Math.abs(x - 214) / 92);
      if (k <= 0) continue;
      const seg = Math.floor(x / 5 + t * (0.6 + (y % 3) * 0.5) * (y % 2 ? 1 : -1));
      const v = hash(seg, y);
      if (v < 0.5 || y % 2 === 0) continue;
      const a = k * (0.25 + 0.6 * v) * (1 - dy * 0.75);
      ctx.fillStyle = x < 212 ? `rgba(192,132,252,${a.toFixed(2)})` : `rgba(251,146,60,${a.toFixed(2)})`;
      ctx.fillRect(x * S, y * S, S * (v > 0.8 ? 3 : 1), S);
    }
  }
  // bright reflection lines near the horizon
  for (const [y, w] of [[221, 22], [223, 15], [226, 10]] as [number, number][]) {
    P(212 - w, y, w, 1, `rgba(216,150,255,${0.6 + 0.2 * Math.sin(t * 2 + y)})`);
    P(212, y, w * 3, 1, `rgba(251,146,60,${0.4 + 0.15 * Math.sin(t * 2 + y)})`);
  }
}
