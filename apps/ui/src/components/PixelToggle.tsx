"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/* -------------------------------------------------------------------------- */
/*  Pixel-art toggle switch                                                   */
/*  - Procedurally drawn on a 52x30 pixel grid (ImageData), scaled with       */
/*    image-rendering: pixelated so every pixel stays crisp at any size.      */
/*  - Click / tap / Space / Enter toggles it (real <button role="switch">).   */
/*  - Spring-driven knob with squash & stretch, press squish, colour morph    */
/*    between ON (purple) and OFF (dusk), twinkling sparkles + pop on toggle. */
/* -------------------------------------------------------------------------- */

export const GW = 52;
export const GH = 30;

type RGB = [number, number, number];

const hex = (h: string): RGB => [
  parseInt(h.slice(1, 3), 16),
  parseInt(h.slice(3, 5), 16),
  parseInt(h.slice(5, 7), 16),
];
const mix = (a: RGB, b: RGB, t: number): RGB => [
  a[0] + (b[0] - a[0]) * t,
  a[1] + (b[1] - a[1]) * t,
  a[2] + (b[2] - a[2]) * t,
];
const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v));

const OUTLINE = hex("#0b0820");

const ON = {
  hi: hex("#c3a0ff"),
  top: hex("#9a5cf7"),
  mid: hex("#7d41ea"),
  low: hex("#6a34d2"),
  shade: hex("#5226b4"),
  edge: hex("#3f1d94"),
};
const OFF = {
  hi: hex("#7d7bb0"),
  top: hex("#4f4a80"),
  mid: hex("#413c6c"),
  low: hex("#352f5a"),
  shade: hex("#2a2548"),
  edge: hex("#1d1936"),
};

const KNOB_ON = [hex("#ffffff"), hex("#f1eaff"), hex("#d8c9fa"), hex("#b7a1ee")];
const KNOB_OFF = [hex("#f1f0fa"), hex("#dedcef"), hex("#c1bede"), hex("#a3a0c6")];

export type ToggleFrame = {
  /** knob position 0 (left/off) .. 1 (right/on); may overshoot slightly */
  pos: number;
  /** horizontal stretch from velocity 0..1 */
  squash: number;
  /** pointer press 0..1 */
  press: number;
  /** seconds, drives sparkle twinkle */
  time: number;
  /** 1 -> 0 burst after a toggle */
  pop: number;
};

export function drawToggle(data: Uint8ClampedArray, f: ToggleFrame) {
  data.fill(0);
  const on = clamp(f.pos);

  const put = (x: number, y: number, c: RGB, a = 1) => {
    if (x < 0 || y < 0 || x >= GW || y >= GH) return;
    const i = (y * GW + x) * 4;
    if (a >= 1 || data[i + 3] === 0) {
      data[i] = c[0];
      data[i + 1] = c[1];
      data[i + 2] = c[2];
      data[i + 3] = a >= 1 ? 255 : Math.round(a * 255);
    } else {
      data[i] = data[i] * (1 - a) + c[0] * a;
      data[i + 1] = data[i + 1] * (1 - a) + c[1] * a;
      data[i + 2] = data[i + 2] * (1 - a) + c[2] * a;
    }
  };

  const pal = {
    hi: mix(OFF.hi, ON.hi, on),
    top: mix(OFF.top, ON.top, on),
    mid: mix(OFF.mid, ON.mid, on),
    low: mix(OFF.low, ON.low, on),
    shade: mix(OFF.shade, ON.shade, on),
    edge: mix(OFF.edge, ON.edge, on),
  };

  /* ---- track (capsule) ---------------------------------------------------- */
  const CY = 16;
  const R = 12;
  const CX0 = 13;
  const CX1 = 39;
  const inPill = new Uint8Array(GW * GH);
  for (let y = 0; y < GH; y++) {
    for (let x = 0; x < GW; x++) {
      const px = x + 0.5;
      const py = y + 0.5;
      const d = Math.hypot(px - clamp(px, CX0, CX1), py - CY);
      if (d > R) continue;
      inPill[y * GW + x] = 1;
      if (d > R - 1) {
        put(x, y, OUTLINE);
        continue;
      }
      const depth = R - 1 - d;
      const t = (py - (CY - R)) / (R * 2) + (((x + y) & 1) === 0 ? 0.025 : -0.025);
      let c = t < 0.2 ? pal.top : t < 0.52 ? pal.mid : t < 0.8 ? pal.low : pal.shade;
      if (depth < 1.15) {
        if (py < CY - 1 || (px < CX0 && py < CY + 3)) c = pal.hi;
        else if (py > CY + 4) c = pal.edge;
      } else if (depth < 2.15 && py > CY + 6) {
        c = pal.shade;
      }
      put(x, y, c);
    }
  }

  /* ---- knob --------------------------------------------------------------- */
  const kx = 13.5 + (38.5 - 13.5) * f.pos;
  const rx = 9 * (1 + 0.16 * f.squash + 0.07 * f.press);
  const ry = 9 * (1 - 0.1 * f.squash - 0.05 * f.press);
  const kc = KNOB_OFF.map((c, i) => mix(c, KNOB_ON[i], on));

  for (let y = 0; y < GH; y++) {
    for (let x = 0; x < GW; x++) {
      if (!inPill[y * GW + x]) continue;
      const n = Math.hypot((x + 0.5 - kx - 1.2) / rx, (y + 0.5 - CY - 1.4) / ry);
      if (n <= 1.02) put(x, y, hex("#1a0a52"), 0.4);
    }
  }
  for (let y = 0; y < GH; y++) {
    for (let x = 0; x < GW; x++) {
      const ux = (x + 0.5 - kx) / rx;
      const uy = (y + 0.5 - CY) / ry;
      const n = Math.hypot(ux, uy);
      if (n > 1) continue;
      const rr = (rx + ry) / 2;
      if (n * rr > rr - 1.05) {
        put(x, y, OUTLINE);
        continue;
      }
      const s = ux * 0.45 + uy * 0.85;
      const c = s < -0.55 ? kc[0] : s < 0.2 ? kc[1] : s < 0.58 ? kc[2] : kc[3];
      put(x, y, c);
    }
  }
  const gx = Math.round(kx - rx * 0.5);
  const gy = Math.round(CY - ry * 0.55);
  put(gx, gy, [255, 255, 255]);
  put(gx + 1, gy, [255, 255, 255]);
  put(gx, gy + 1, [255, 255, 255]);

  /* ---- sparkles ----------------------------------------------------------- */
  const sparkle = (cx: number, cy: number, len: number, phase: number) => {
    const tw = 0.5 + 0.5 * Math.sin(f.time * 3.2 + phase);
    const alpha = (0.3 + 0.7 * on) * (0.78 + 0.22 * tw);
    const L = Math.max(1, Math.round(len * (0.55 + 0.45 * tw) + f.pop * 2));
    const arm = mix([196, 170, 255], [255, 255, 255], 0.65);
    for (let i = 1; i <= L; i++) {
      const a = alpha * (1 - (i - 1) / (L + 3));
      put(cx + i, cy, arm, a);
      put(cx - i, cy, arm, a);
      put(cx, cy + i, arm, a);
      put(cx, cy - i, arm, a);
    }
    put(cx, cy, [255, 255, 255], Math.min(1, alpha + 0.2));
  };
  sparkle(11, 10, 3, 0);
  sparkle(7, 13, 2, 2.1);
  sparkle(47, 24, 3, 4.2);
}

/* -------------------------------------------------------------------------- */
/*  Component                                                                 */
/* -------------------------------------------------------------------------- */

export type PixelToggleProps = {
  checked?: boolean;
  defaultChecked?: boolean;
  onCheckedChange?: (checked: boolean) => void;
  /** CSS width of the switch in px (height follows 52:30). */
  width?: number;
  disabled?: boolean;
  "aria-label"?: string;
  className?: string;
};

export function PixelToggle({
  checked,
  defaultChecked = true,
  onCheckedChange,
  width = 220,
  disabled = false,
  className = "",
  ...rest
}: PixelToggleProps) {
  const isControlled = checked !== undefined;
  const [inner, setInner] = useState(defaultChecked);
  const value = isControlled ? checked : inner;

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const targetRef = useRef(value ? 1 : 0);
  const popAtRef = useRef(-10);
  const pressRef = useRef(0);
  const firstRef = useRef(true);

  useEffect(() => {
    targetRef.current = value ? 1 : 0;
    if (firstRef.current) firstRef.current = false;
    else popAtRef.current = performance.now() / 1000;
  }, [value]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const img = ctx.createImageData(GW, GH);

    let pos = targetRef.current;
    let vel = 0;
    let pressV = 0;
    let raf = 0;
    let last = performance.now();
    let acc = 0;

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      if (document.hidden) {
        last = now;
        return;
      }
      let dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      acc += dt;
      if (acc < 1 / 40) return;
      dt = acc;
      acc = 0;

      const target = targetRef.current;
      if (reduced) {
        pos = target;
        vel = 0;
      } else {
        const k = 320;
        const c = 19;
        vel += (k * (target - pos) - c * vel) * dt;
        pos += vel * dt;
        if (Math.abs(target - pos) < 0.002 && Math.abs(vel) < 0.01) {
          pos = target;
          vel = 0;
        }
      }
      pressV += (pressRef.current - pressV) * Math.min(1, dt * 22);

      const t = now / 1000;
      drawToggle(img.data, {
        pos,
        squash: clamp(Math.abs(vel) * 0.22),
        press: pressV,
        time: reduced ? 0 : t,
        pop: clamp(1 - (t - popAtRef.current) / 0.45),
      });
      ctx.putImageData(img, 0, 0);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, []);

  const toggle = useCallback(() => {
    if (disabled) return;
    const next = !value;
    if (!isControlled) setInner(next);
    onCheckedChange?.(next);
  }, [disabled, value, isControlled, onCheckedChange]);

  return (
    <button
      type="button"
      role="switch"
      aria-checked={value}
      aria-label={rest["aria-label"] ?? "Toggle"}
      disabled={disabled}
      onClick={toggle}
      onPointerDown={() => {
        if (!disabled) pressRef.current = 1;
      }}
      onPointerUp={() => (pressRef.current = 0)}
      onPointerLeave={() => {
        pressRef.current = 0;
      }}
      onPointerCancel={() => (pressRef.current = 0)}
      className={`relative inline-block cursor-pointer select-none rounded-full border-0 bg-transparent p-0 outline-none transition-[filter,transform] duration-150 hover:brightness-110 focus-visible:ring-2 focus-visible:ring-violet-300 focus-visible:ring-offset-2 focus-visible:ring-offset-black active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-50 ${className}`}
      style={{ width, aspectRatio: `${GW} / ${GH}`, WebkitTapHighlightColor: "transparent" }}
    >
      <canvas
        ref={canvasRef}
        width={GW}
        height={GH}
        className="pointer-events-none block h-full w-full"
        style={{ imageRendering: "pixelated" }}
      />
    </button>
  );
}

export default PixelToggle;
