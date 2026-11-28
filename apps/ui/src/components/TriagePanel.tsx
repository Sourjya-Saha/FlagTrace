"use client";

import type { TriageBriefOut } from "@/lib/types";
import { SectionHeading } from "./SectionHeading";

interface TriagePanelProps {
  triage?: TriageBriefOut | null;
  status?: string;
}

export function TriagePanel({ triage, status }: TriagePanelProps) {
  if (!triage) {
    if (status === "RESOLVED") return null;
    return (
      <section className="pixel-panel border-t-4 border-t-[#38bdf8] p-4 space-y-2">
        <SectionHeading title="AI Triage Brief (2 AM)" rightLabel="READ-ONLY AGENT · 0 WRITE PERMS" />
        <p className="text-sm text-[var(--muted)]">
          AI Triage Sidecar is inspecting Flagsmith state, code paths, and concurrent changes…
        </p>
      </section>
    );
  }

  return (
    <section className="pixel-panel border-t-4 border-t-[#38bdf8] p-4 space-y-4">
      <SectionHeading
        title="AI Triage Brief (2 AM)"
        rightLabel={`READ-ONLY AGENT · 0 WRITE PERMS · ${triage.model.toUpperCase()}`}
      />

      <div className="grid gap-3 md:grid-cols-2 text-sm">
        <div className="border border-[var(--hairline)] bg-[#050312]/40 p-3">
          <div className="micro-label mb-1 text-[#38bdf8]">CODE PATH</div>
          <p className="text-[var(--ink)]">{triage.code_path}</p>
        </div>

        <div className="border border-[var(--hairline)] bg-[#050312]/40 p-3">
          <div className="micro-label mb-1 text-[#f43f5e]">FAULT MECHANISM</div>
          <p className="text-[var(--ink)]">{triage.fault_mechanism}</p>
        </div>

        <div className="border border-[var(--hairline)] bg-[#050312]/40 p-3">
          <div className="micro-label mb-1 text-[#e879f9]">BLAST RADIUS & RED HERRINGS</div>
          <p className="text-[var(--ink)]">{triage.blast_radius}</p>
        </div>

        <div className="border border-[var(--hairline)] bg-[#050312]/40 p-3">
          <div className="micro-label mb-1 text-[#f59e0b]">CONFLICT & SAFETY</div>
          <p className="text-[var(--ink)]">{triage.conflict_status}</p>
        </div>
      </div>

      <div className="border-l-2 border-[#38bdf8] bg-[#38bdf8]/10 p-3 text-sm text-[var(--ink)]">
        <span className="micro-label mr-2 text-[#38bdf8]">SUGGESTED HUMAN ACTION:</span>
        {triage.recommendation}
      </div>

      {triage.evidence_refs.length > 0 ? (
        <div className="flex flex-wrap gap-2 text-xs text-[var(--muted)]">
          <span className="micro-label">EVIDENCE REFS:</span>
          {triage.evidence_refs.map((ref) => (
            <code
              key={ref}
              className="border border-[var(--hairline)] bg-[#050312]/60 px-2 py-0.5 text-[var(--ink)]"
            >
              {ref}
            </code>
          ))}
        </div>
      ) : null}
    </section>
  );
}
