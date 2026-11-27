"use client";

import React from "react";

export function SectionHeading({
  title,
  rightLabel,
  children,
  className = "",
}: {
  title: string;
  rightLabel?: string;
  children?: React.ReactNode;
  className?: string;
}) {
  const words = (title || "").trim().split(/\s+/);
  const mainWords = words.length > 1 ? words.slice(0, -1).join(" ") : words[0] || "";
  const lastWord = words.length > 1 ? words[words.length - 1] : "";

  return (
    <div
      className={`mb-5 flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--hairline)] pb-3 ${className}`}
    >
      <h2 className="section-heading">
        <span>{mainWords}</span>
        {lastWord ? (
          <>
            {" "}
            <span className="accent-italic">{lastWord}</span>
          </>
        ) : null}
      </h2>
      {rightLabel ? <span className="micro-label">{rightLabel}</span> : null}
      {children}
    </div>
  );
}
