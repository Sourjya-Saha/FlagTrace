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
        </>
      ) : null}

      {fixProposal ? (
        <div className="border-t border-[var(--hairline)] pt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="micro-label text-emerald-400">
                AUTONOMOUS SANDBOX FIX PROPOSAL
              </span>
              <div className="font-mono text-xs text-[var(--muted)]">
                {fixProposal.target_file} · {fixProposal.model}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`border px-2 py-0.5 font-mono text-xs ${
                  fixProposal.verify_passed
                    ? "border-emerald-400/50 bg-emerald-400/10 text-emerald-300"
                    : "border-rose-400/50 bg-rose-400/10 text-rose-300"
                }`}
              >
                {fixProposal.verify_passed ? "SANDBOX PYTEST PASSED" : "SANDBOX CHECK FAILED"}
              </span>
              <span className="border border-[var(--hairline)] bg-[#050312]/60 px-2 py-0.5 font-mono text-xs text-[var(--ink)]">
                {fixProposal.status}
              </span>
            </div>
          </div>

          <div className="grid gap-3 md:grid-cols-2 text-xs font-mono">
            <div className="border border-rose-500/30 bg-rose-950/20 p-3">
              <div className="micro-label mb-1 text-rose-300">BEFORE (ISOLATED SANDBOX REPRO)</div>
              <pre className="whitespace-pre-wrap text-[var(--ink)]">{fixProposal.repro_output}</pre>
            </div>
            <div className="border border-emerald-500/30 bg-emerald-950/20 p-3">
              <div className="micro-label mb-1 text-emerald-300">AFTER (PATCHED SANDBOX VERIFY)</div>
              <pre className="whitespace-pre-wrap text-[var(--ink)]">{fixProposal.verify_output}</pre>
            </div>
          </div>

          <div className="border border-[var(--hairline)] bg-[#050312]/70 p-3">
            <div className="micro-label mb-2 text-[#a78bfa]">PROPOSED UNIFIED DIFF</div>
            <pre className="overflow-x-auto text-xs font-mono leading-relaxed text-[var(--ink)]">
              {fixProposal.patch_diff}
            </pre>
          </div>

          {fixProposal.status === "PROPOSED" && onApproveFix ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--hairline)] pt-2">
              <span className="text-xs text-[var(--muted)]">
                Zero auto-write to production. Approving marks fix authorized as{" "}
                <code className="text-[var(--ink)]">{approver || "allow-listed user"}</code>.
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
            <div className="text-xs text-emerald-300 font-mono">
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
