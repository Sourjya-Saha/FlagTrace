"use client";

import type { AssessmentOut } from "@/lib/types";
import LiquidGlassButton from "./LiquidGlassButton";
import { SectionHeading } from "./SectionHeading";
import { StateBadge } from "./StateBadge";

interface EvidencePanelProps {
  assessments: AssessmentOut[];
  attributionCoverage: number | null;
  causalityNote?: string;
  grafanaUrl?: string | null;
}

export function EvidencePanel({
  assessments,
  attributionCoverage,
  causalityNote = "Causality not established",
  grafanaUrl,
}: EvidencePanelProps) {
  const covPct =
    attributionCoverage !== null ? `${(attributionCoverage * 100).toFixed(1)}%` : "unknown";

  return (
    <section className="border-t border-[var(--hairline)] pt-5">
      <SectionHeading
        title="Statistical Evidence"
        rightLabel={`ATTRIBUTION COVERAGE: ${covPct}`}
      />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted)]">
        <p>
          Sequential-safe rule: P(worse) ≥ 0.99 across 3 consecutive looks ·{" "}
          <span className="font-semibold text-[var(--accent)]">{causalityNote}</span>
        </p>
        {grafanaUrl ? (
          <LiquidGlassButton
            href={grafanaUrl}
            target="_blank"
            rel="noreferrer"
            variant="accent"
            size="sm"
          >
            Open in Grafana Explore ↗
          </LiquidGlassButton>
        ) : null}
      </div>

      {assessments.length === 0 ? (
        <p className="text-sm text-[var(--muted)]">No assessments recorded yet.</p>
      ) : (
        <div className="pixel-panel overflow-x-auto">
          <table className="w-full text-left text-base">
            <thead className="border-b-2 border-[var(--hairline)] bg-[#050312]/40">
              <tr className="micro-label">
                <th className="px-4 py-3">SLI</th>
                <th className="px-3 py-3">Variant</th>
                <th className="px-3 py-3">Control</th>
                <th className="px-3 py-3">Treatment</th>
                <th className="px-3 py-3">P(worse)</th>
                <th className="px-3 py-3">Verdict</th>
                <th className="px-4 py-3">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--hairline)] text-[var(--ink)]">
              {assessments.slice(0, 8).map((a) => {
                const isLatency = a.sli.includes("latency");
                const fmtVal = (v: number | null) =>
                  v === null ? "—" : isLatency ? `${v.toFixed(1)}ms` : `${(v * 100).toFixed(2)}%`;
                return (
                  <tr key={a.id} className="table-row-hover">
                    <td className="table-serif px-4 py-3">{a.sli}</td>
                    <td className="px-3 py-3 font-serif text-xs">{a.variant}</td>
                    <td className="tabular-nums px-3 py-3">
                      {fmtVal(a.control_value)}{" "}
                      <span className="text-[var(--muted)]">(n={a.control_n})</span>
                    </td>
                    <td className="tabular-nums px-3 py-3">
                      {fmtVal(a.value)}{" "}
                      <span className="text-[var(--muted)]">(n={a.n})</span>
                    </td>
                    <td className="tabular-nums px-3 py-3 font-serif text-xs text-[var(--accent)]">
                      {a.p_worse !== null ? a.p_worse.toFixed(3) : "threshold"}
                    </td>
                    <td className="px-3 py-3">
                      <StateBadge state={a.verdict} />
                    </td>
                    <td className="px-4 py-3 text-[var(--muted)]">{a.reason ?? "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
