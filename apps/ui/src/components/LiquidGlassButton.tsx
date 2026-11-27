"use client";

import React, { ReactNode, CSSProperties } from "react";

interface LiquidGlassButtonProps {
  children: ReactNode;
  onClick?: (e: React.MouseEvent<HTMLElement>) => void;
  href?: string;
  target?: string;
  rel?: string;
  disabled?: boolean;
  className?: string;
  style?: CSSProperties;
  variant?: "default" | "accent" | "subtle" | "dark";
  size?: "sm" | "md" | "lg";
  options?: Record<string, unknown>;
  as?: "button" | "a" | "div";
  type?: "button" | "submit" | "reset";
}

export default function LiquidGlassButton({
  children,
  onClick,
  href,
  target,
  rel,
  disabled = false,
  className = "",
  style = {},
  variant = "default",
  size = "md",
  as = "button",
  type = "button",
}: LiquidGlassButtonProps) {
  const variantStyles: Record<string, string> = {
    default:
      "bg-[#1b1442] hover:bg-[#291f63] text-white border-2 border-[#7c6af2]/75 hover:border-[#a78bfa] shadow-[inset_0_2px_0_rgba(255,255,255,0.2),inset_0_-3px_0_rgba(0,0,0,0.55),0_3px_0_#050312] hover:-translate-y-[2px] hover:shadow-[inset_0_2px_0_rgba(255,255,255,0.28),inset_0_-3px_0_rgba(0,0,0,0.55),0_5px_0_#050312]",
    accent:
      "bg-[#6d28d9] hover:bg-[#7e22ce] text-white border-2 border-[#e879f9]/85 hover:border-[#f0abfc] shadow-[inset_0_2px_0_rgba(255,255,255,0.28),inset_0_-3px_0_rgba(0,0,0,0.45),0_3px_0_#050312] hover:-translate-y-[2px] hover:shadow-[inset_0_2px_0_rgba(255,255,255,0.35),inset_0_-3px_0_rgba(0,0,0,0.45),0_5px_0_#050312]",
    subtle:
      "bg-[#100c29]/85 hover:bg-[#1c1545] text-white/90 border-2 border-white/25 hover:border-white/45 shadow-[inset_0_2px_0_rgba(255,255,255,0.12),0_2px_0_#050312] hover:-translate-y-[1px] hover:shadow-[inset_0_2px_0_rgba(255,255,255,0.2),0_3px_0_#050312]",
    dark:
      "bg-[#0d0a22]/85 hover:bg-[#1a1340] text-white border-2 border-[#916BBF]/55 hover:border-[#e879f9]/80 shadow-[inset_0_2px_0_rgba(255,255,255,0.14),inset_0_-3px_0_rgba(0,0,0,0.6),0_3px_0_#050312] hover:-translate-y-[2px] hover:shadow-[inset_0_2px_0_rgba(255,255,255,0.22),inset_0_-3px_0_rgba(0,0,0,0.6),0_5px_0_#050312]",
  };

  const sizeStyles: Record<string, string> = {
    sm: "px-3.5 py-1.5 text-[11px] gap-1.5",
    md: "px-5 py-2 text-xs gap-2",
    lg: "px-6 py-3 text-sm gap-2.5",
  };

  const baseClasses = `
    relative inline-flex items-center justify-center whitespace-nowrap select-none cursor-pointer
    rounded-none font-serif tracking-wide transition-all duration-150
    active:translate-y-[2px] active:shadow-[inset_0_2px_0_rgba(0,0,0,0.45),0_0_0_#050312]
    disabled:opacity-50 disabled:cursor-not-allowed
    ${variantStyles[variant] || variantStyles.default}
    ${sizeStyles[size] || sizeStyles.md}
    ${className}
  `.trim();

  if (href || as === "a") {
    return (
      <a
        href={href}
        onClick={onClick}
        target={target}
        rel={rel || (target === "_blank" ? "noopener noreferrer" : undefined)}
        className={baseClasses}
        style={style}
      >
        <span className="relative z-10 inline-flex items-center gap-[inherit]">{children}</span>
      </a>
    );
  }

  if (as === "div") {
    return (
      <div onClick={onClick} className={baseClasses} style={style}>
        <span className="relative z-10 inline-flex items-center gap-[inherit]">{children}</span>
      </div>
    );
  }

  return (
    <button
      onClick={onClick}
      disabled={disabled}
      type={type}
      className={baseClasses}
      style={style}
    >
      <span className="relative z-10 inline-flex items-center gap-[inherit]">{children}</span>
    </button>
  );
}
