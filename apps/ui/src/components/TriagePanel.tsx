"use client";

import type { FixProposalOut, TriageBriefOut } from "@/lib/types";
import LiquidGlassButton from "./LiquidGlassButton";
import { SectionHeading } from "./SectionHeading";

interface TriagePanelProps {
  triage?: TriageBriefOut | null;
  fixProposal?: FixProposalOut | null;
  status?: string;
  approver?: string;
  onApproveFix?: () => Promise<void> | void;
  fixBusy?: boolean;
}

export function TriagePanel({
  triage,
  fixProposal,
  status,
  approver,
  onApproveFix,
  fixBusy = false,
}: TriagePanelProps) {
  if (!triage && !fixProposal) {
    if (status === "RESOLVED") return null;
    return (
      <section className="pixel-panel border-t-4 border-t-[#38bdf8] p-4 space-y-2">
        <SectionHeading title="AI Triage Brief (2 AM)" rightLabel="READ-ONLY AGENT · 0 WRITE PERMS" />
        <p className="text-sm text-[var(--muted)]">
          AI Triage Sidecar is inspecting Flagsmith state, code paths, and preparing a sandbox patch…
        </p>
      </section>
    );
  }

  return (
    <section className="pixel-panel border-t-4 border-t-[#38bdf8] p-4 space-y-5">
      {triage ? (
        <>
          <SectionHeading
            title="AI Triage Brief (2 AM)"
            rightLabel={`READ-ONLY AGENT · 0 WRITE PERMS · ${triage.model.toUpperCase()}`}
          />

          <div className="grid gap-3 md:grid-cols-2 text-base">
            <div className="border-2 border-[var(--hairline)] border-t-2 border-t-[#38bdf8] bg-[#06050e]/75 p-3">
              <div className="micro-label mb-1.5 text-[#38bdf8]">CODE PATH</div>
              <p className="break-words text-[var(--ink)]">{triage.code_path}</p>
            </div>

            <div className="border-2 border-[var(--hairline)] border-t-2 border-t-[#f43f5e] bg-[#06050e]/75 p-3">
              <div className="micro-label mb-1.5 text-[#f43f5e]">FAULT MECHANISM</div>
              <p className="break-words text-[var(--ink)]">{triage.fault_mechanism}</p>
            </div>

            <div className="border-2 border-[var(--hairline)] border-t-2 border-t-[#e879f9] bg-[#06050e]/75 p-3">
              <div className="micro-label mb-1.5 text-[#e879f9]">BLAST RADIUS & RED HERRINGS</div>
              <p className="break-words text-[var(--ink)]">{triage.blast_radius}</p>
            </div>

            <div className="border-2 border-[var(--hairline)] border-t-2 border-t-[#f59e0b] bg-[#06050e]/75 p-3">
              <div className="micro-label mb-1.5 text-[#f59e0b]">CONFLICT & SAFETY</div>
              <p className="break-words text-[var(--ink)]">{triage.conflict_status}</p>
            </div>
          </div>

          <div className="border-2 border-[var(--hairline)] border-l-4 border-l-[#38bdf8] bg-[#06050e]/75 p-3 text-base text-[var(--ink)]">
            <span className="micro-label mr-2 text-[#38bdf8]">SUGGESTED HUMAN ACTION:</span>
            {triage.recommendation}
          </div>

          {triage.evidence_refs.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]">
              <span className="micro-label">EVIDENCE REFS:</span>
              {triage.evidence_refs.map((ref) => (
                <code
                  key={ref}
                  className="border-2 border-[var(--hairline)] bg-[#06050e]/85 px-2.5 py-0.5 font-mono text-[var(--ink)]"
                >
                  {ref}
                </code>
              ))}
            </div>
          ) : null}
        </>
      ) : null}

      {fixProposal ? (
        <div className="border-t-2 border-[var(--hairline)] pt-4 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="micro-label text-emerald-400">
                AUTONOMOUS SANDBOX FIX PROPOSAL
              </span>
              <div className="mt-0.5 font-mono text-xs text-[var(--muted)]">
                {fixProposal.target_file} · {fixProposal.model}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`border-2 px-2.5 py-0.5 font-serif text-[10px] tracking-wider ${
                  fixProposal.verify_passed
                    ? "border-emerald-400/70 bg-emerald-950/60 text-emerald-300"
                    : "border-rose-400/70 bg-rose-950/60 text-rose-300"
                }`}
              >
                {fixProposal.verify_passed ? "SANDBOX PYTEST PASSED" : "SANDBOX CHECK FAILED"}
              </span>
              <span className="border-2 border-[var(--hairline)] bg-[#06050e]/85 px-2.5 py-0.5 font-serif text-[10px] tracking-wider text-[var(--ink)]">
                {fixProposal.status}
              </span>
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2 text-xs font-mono">
            <div className="border-2 border-rose-500/40 border-t-4 border-t-rose-500 bg-[#0d050c]/80 p-3">
              <div className="micro-label mb-2 text-rose-300">BEFORE (ISOLATED SANDBOX REPRO)</div>
              <pre className="max-h-44 overflow-y-auto overflow-x-hidden whitespace-pre-wrap break-words text-[11px] leading-relaxed text-[var(--ink)]">
                {fixProposal.repro_output}
              </pre>
            </div>
            <div className="border-2 border-emerald-500/40 border-t-4 border-t-emerald-400 bg-[#040d0a]/80 p-3">
              <div className="micro-label mb-2 text-emerald-300">AFTER (PATCHED SANDBOX VERIFY)</div>
              <pre className="max-h-44 overflow-y-auto overflow-x-hidden whitespace-pre-wrap break-words text-[11px] leading-relaxed text-[var(--ink)]">
                {fixProposal.verify_output}
              </pre>
            </div>
          </div>

          <div className="border-2 border-[var(--hairline)] border-t-4 border-t-[#a78bfa] bg-[#06050e]/85 p-3">
            <div className="micro-label mb-2 text-[#a78bfa]">PROPOSED UNIFIED DIFF</div>
            <pre className="max-h-64 overflow-auto text-xs font-mono leading-relaxed">
              {fixProposal.patch_diff.split("\n").map((line, i) => {
                const cls =
                  line.startsWith("+") && !line.startsWith("+++")
                    ? "bg-emerald-500/15 text-emerald-300"
                    : line.startsWith("-") && !line.startsWith("---")
                      ? "bg-rose-500/15 text-rose-300"
                      : line.startsWith("@@")
                        ? "text-[#e879f9]"
                        : "text-[var(--ink)]";
                return (
                  <div key={i} className={`px-1.5 ${cls}`}>
                    {line || " "}
                  </div>
                );
              })}
            </pre>
          </div>

          {fixProposal.status === "PROPOSED" && onApproveFix ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t-2 border-[var(--hairline)] pt-3">
              <span className="text-base text-[var(--muted)]">
                Zero auto-write to production. Approving marks fix authorized as{" "}
                <code className="font-mono text-xs text-[var(--ink)]">
                  {approver || "allow-listed user"}
                </code>
                .
              </span>
              <LiquidGlassButton
                onClick={() => onApproveFix()}
                disabled={fixBusy}
                variant="accent"
                size="sm"
              >
                {fixBusy ? "Approving..." : "Approve Fix Patch"}
              </LiquidGlassButton>
            </div>
          ) : fixProposal.applied_by ? (
            <div className="text-sm text-emerald-300 font-mono">
              Approved for PR/apply by {fixProposal.applied_by}
              {fixProposal.applied_at
                ? ` at ${new Date(fixProposal.applied_at).toLocaleString()}`
                : ""}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
