"use client";

import React from "react";

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  children?: React.ReactNode;
  className?: string;
}

export function PageHeader({ title, subtitle, children, className = "" }: PageHeaderProps) {
  const words = (title || "").trim().split(/\s+/);
  const mainWords = words.length > 1 ? words.slice(0, -1).join(" ") : words[0] || "";
  const lastWord = words.length > 1 ? words[words.length - 1] : "";

  return (
    <div className={`mb-8 ${className}`}>
      <div className="flex flex-col justify-between gap-4 pb-4 sm:flex-row sm:items-end">
        <div>
          <h1 className="page-title">
            <span>{mainWords}</span>
            {lastWord ? (
              <>
                {" "}
                <span className="accent-italic">{lastWord}</span>
              </>
            ) : null}
          </h1>
          {subtitle ? (
            <p className="mt-1.5 font-sans text-xs tracking-wide text-[var(--muted)]">{subtitle}</p>
          ) : null}
        </div>
        {children ? <div className="flex flex-wrap items-center gap-3">{children}</div> : null}
      </div>
      <div className="w-full border-b-2 border-[var(--ink)]" />
    </div>
  );
}
