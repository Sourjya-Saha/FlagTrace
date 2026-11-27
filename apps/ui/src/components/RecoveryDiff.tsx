"use client";

import type { ConflictDiffOut, SnapshotOut } from "@/lib/types";
import { SectionHeading } from "./SectionHeading";
import { StateBadge } from "./StateBadge";

interface RecoveryDiffProps {
  beforeSnapshot: SnapshotOut | null;
  afterSnapshot: SnapshotOut | null;
  currentSnapshot: Record<string, unknown> | null;
  conflict: ConflictDiffOut | null;
  hasConflict: boolean;
}

export function RecoveryDiff({
  beforeSnapshot,
  afterSnapshot,
  currentSnapshot,
  conflict,
  hasConflict,
}: RecoveryDiffProps) {
  const beforeJson = conflict?.before_state ?? beforeSnapshot?.state_json ?? null;
  const afterJson = conflict?.after_state ?? afterSnapshot?.state_json ?? null;
  const currentJson = conflict?.current_state ?? currentSnapshot ?? null;

  return (
    <section className="border-t border-[var(--hairline)] pt-5">
      <SectionHeading
        title="Recovery Center & 3-Way Diff"
        rightLabel={
          beforeSnapshot
            ? `PROVENANCE: ${beforeSnapshot.provenance.toUpperCase()}`
            : "PROVENANCE: UNKNOWN"
        }
      />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-[var(--muted)]">
          Exact restore is offered only when before-state completeness is COMPLETE.
        </p>
        <div className="flex flex-col items-end gap-1.5">
          {beforeSnapshot ? (
            <StateBadge state={beforeSnapshot.completeness} />
          ) : (
            <StateBadge state="UNKNOWN" />
          )}
          {hasConflict ? <StateBadge state="CONFLICT" /> : null}
        </div>
      </div>

      {conflict ? (
        <div className="pixel-panel mb-4 border-l-4 border-l-[var(--accent)] bg-[var(--accent-soft)] p-3.5 text-base text-[var(--ink)]">
          <p className="font-semibold text-[var(--accent)]">Rollback blocked: {conflict.detail}</p>
          <p className="mt-1 font-mono text-sm text-[var(--ink)]">
            Expected hash: {conflict.expected_hash?.slice(0, 12) ?? "—"} | Current hash:{" "}
            {conflict.current_hash?.slice(0, 12) ?? "—"}
          </p>
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-3">
        <div className="pixel-panel border-t-4 border-t-[#7c6af2] p-3.5">
          <div className="mb-2 flex items-center justify-between border-b-2 border-[var(--hairline)] pb-1.5">
            <span className="micro-label text-[var(--ink)]">Before (Restore Target)</span>
            <span className="font-mono text-xs text-[var(--muted)]">
              {beforeSnapshot?.state_hash.slice(0, 8) ?? "—"}
            </span>
          </div>
          <pre className="max-h-56 overflow-auto font-mono text-xs text-[var(--ink)]">
            {beforeJson ? JSON.stringify(beforeJson, null, 2) : "Unavailable"}
          </pre>
        </div>

        <div className="pixel-panel border-t-4 border-t-[var(--accent)] p-3.5">
          <div className="mb-2 flex items-center justify-between border-b-2 border-[var(--hairline)] pb-1.5">
            <span className="micro-label text-[var(--accent)]">After (Breaching Change)</span>
            <span className="font-mono text-xs text-[var(--muted)]">
              {afterSnapshot?.state_hash.slice(0, 8) ?? "—"}
            </span>
          </div>
          <pre className="max-h-56 overflow-auto font-mono text-xs text-[var(--ink)]">
            {afterJson ? JSON.stringify(afterJson, null, 2) : "Unavailable"}
          </pre>
        </div>

        <div className="pixel-panel border-t-4 border-t-emerald-400 p-3.5">
          <div className="mb-2 flex items-center justify-between border-b-2 border-[var(--hairline)] pb-1.5">
            <span className="micro-label text-[var(--ink)]">Current (Live Flagsmith)</span>
            <span className="font-mono text-xs text-[var(--muted)]">
              {conflict?.current_hash?.slice(0, 8) ?? "live"}
            </span>
          </div>
          <pre className="max-h-56 overflow-auto font-mono text-xs text-[var(--ink)]">
            {currentJson ? JSON.stringify(currentJson, null, 2) : "Unavailable"}
          </pre>
        </div>
      </div>
    </section>
  );
}
