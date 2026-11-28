"use client";

import { use, useState } from "react";
import useSWR from "swr";
import { ApiError, apiPost, swrFetcher } from "@/lib/api";
import { toMarkdown } from "@/lib/postmortem";
import type { IncidentDetailOut, IncidentSeriesOut } from "@/lib/types";
import { BarList } from "@/components/BarList";
import { EvidencePanel } from "@/components/EvidencePanel";
import { IncidentChart } from "@/components/IncidentChart";
import LiquidGlassButton from "@/components/LiquidGlassButton";
import { PageHeader } from "@/components/PageHeader";
import { RecoveryDiff } from "@/components/RecoveryDiff";
import { SectionHeading } from "@/components/SectionHeading";
import { StateBadge } from "@/components/StateBadge";
import { TriagePanel } from "@/components/TriagePanel";

export default function IncidentDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const {
    data: incident,
    error,
    mutate,
  } = useSWR<IncidentDetailOut>(`/incidents/${id}`, swrFetcher, { refreshInterval: 3000 });
  const { data: series } = useSWR<IncidentSeriesOut>(`/incidents/${id}/series?minutes=30`, swrFetcher, {
    refreshInterval: 5000,
  });

  const [approver, setApprover] = useState("arjun@example.com");
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [conflictOverrideNeeded, setConflictOverrideNeeded] = useState(false);
  const [copied, setCopied] = useState(false);
  const [fixBusy, setFixBusy] = useState(false);

  if (error) {
    return (
      <div className="border-l-2 border-[var(--accent)] bg-[var(--accent-soft)] p-4 text-sm text-[var(--ink)]">
        Could not load incident #{id}.
      </div>
    );
  }

  if (!incident) {
    return <div className="micro-label py-12">LOADING INCIDENT #{id}...</div>;
  }

  const primaryRun =
    [...incident.runs]
      .reverse()
      .find(
        (r) =>
          r.state === "AWAITING_OK" &&
          (!r.approval_expires_at || new Date(r.approval_expires_at).getTime() > Date.now())
      ) ??
    incident.runs[incident.runs.length - 1] ??
    null;

  async function handleApprove(strategy: "restore" | "disable", overrideConflict = false) {
    if (!primaryRun) return;
    setActionMsg(null);
    try {
      await apiPost(`/runs/${primaryRun.id}/approve`, {
        approver,
        channel: "dashboard",
        strategy,
        override_conflict: overrideConflict,
      });
      setConflictOverrideNeeded(false);
      setActionMsg(`Action "${strategy}" submitted for run #${primaryRun.id}.`);
      await mutate();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          setConflictOverrideNeeded(true);
          setActionMsg(
            "Conflict detected: Flagsmith state changed after breach. Confirm override below to proceed."
          );
        } else {
          setActionMsg(`Error ${err.status}: ${JSON.stringify(err.body)}`);
        }
      } else {
        setActionMsg("Request failed.");
      }
    }
  }

  async function handleDismiss() {
    if (!primaryRun) return;
    setActionMsg(null);
    try {
      await apiPost(`/runs/${primaryRun.id}/dismiss`, {
        approver,
        channel: "dashboard",
        reason: "Dismissed from dashboard",
      });
      setActionMsg(`Run #${primaryRun.id} dismissed.`);
      await mutate();
    } catch (err) {
      setActionMsg(
        err instanceof ApiError ? `Error ${err.status}: ${JSON.stringify(err.body)}` : "Dismiss failed."
      );
    }
  }

  async function handleApproveFix() {
    if (!incident) return;
    setFixBusy(true);
    setActionMsg(null);
    try {
      await apiPost(`/incidents/${incident.id}/fix/approve`, {
        approver,
        channel: "dashboard",
      });
      setActionMsg(`Sandbox fix patch approved for incident #${incident.id} by ${approver}.`);
      await mutate();
    } catch (err) {
      setActionMsg(
        err instanceof ApiError
          ? `Fix approval error ${err.status}: ${JSON.stringify(err.body)}`
          : "Fix approval failed."
      );
    } finally {
      setFixBusy(false);
    }
  }

  function handleDownloadPostmortem() {
    if (!incident) return;
    const md = toMarkdown(incident);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `flagtrace-incident-${incident.id}.md`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function handleCopyPostmortem() {
    if (!incident) return;
    await navigator.clipboard.writeText(toMarkdown(incident));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title={`Incident #${incident.id} ${incident.title}`}
        subtitle={`Env: ${incident.env} · Opened ${new Date(incident.opened_at).toLocaleString()} · ${incident.causality_note}`}
      >
        <div className="flex flex-col items-start gap-1.5">
          <StateBadge state={incident.status} />
          {primaryRun ? <StateBadge state={primaryRun.state} /> : null}
        </div>
        <LiquidGlassButton onClick={handleCopyPostmortem} variant="dark" size="sm">
          {copied ? "Copied!" : "Copy postmortem"}
        </LiquidGlassButton>
        <LiquidGlassButton onClick={handleDownloadPostmortem} variant="accent" size="sm">
          Download .md
        </LiquidGlassButton>
      </PageHeader>

      {series ? <IncidentChart data={series} /> : null}

      <div className="grid gap-8 lg:grid-cols-3">
        <div className="space-y-8 lg:col-span-2">
          <TriagePanel
            triage={incident.triage}
            fixProposal={incident.fix_proposal}
            status={incident.status}
            approver={approver}
            onApproveFix={handleApproveFix}
            fixBusy={fixBusy}
          />
          <EvidencePanel
            assessments={incident.assessments}
            attributionCoverage={incident.attribution_coverage}
            causalityNote={incident.causality_note}
            grafanaUrl={incident.grafana_url}
          />
          <RecoveryDiff
            beforeSnapshot={incident.before_snapshot}
            afterSnapshot={incident.after_snapshot}
            currentSnapshot={incident.current_snapshot}
            conflict={incident.latest_conflict}
            hasConflict={incident.has_conflict}
          />
        </div>

        <div className="space-y-8">
          <section className="pixel-panel border-t-4 border-t-[#e879f9] p-4">
            <SectionHeading title="Ranked Suspects" rightLabel="HEURISTIC 0–100" />
            {incident.suspects.length === 0 ? (
              <p className="text-base text-[var(--muted)]">No sufficiently supported suspect.</p>
            ) : (
              <div className="space-y-4">
                <BarList
                  items={incident.suspects.map((s, idx) => ({
                    label: s.label,
                    value: s.score,
                    formattedValue: `${s.score.toFixed(1)}`,
                    isHighlight: idx === 0,
                  }))}
                />
                <div className="space-y-2 border-t border-[var(--hairline)] pt-3">
                  {incident.suspects.map((s) => (
                    <p key={s.id} className="text-base text-[var(--muted)]">
                      <strong className="text-[var(--ink)]">{s.label}</strong>: {s.reading} (
                      {s.p_worse !== null ? `P(worse)=${s.p_worse.toFixed(3)}` : "threshold-based"})
                    </p>
                  ))}
                </div>
              </div>
            )}
          </section>

          {primaryRun ? (
            <section className="pixel-panel border-t-4 border-t-[#7c6af2] p-4 space-y-4">
              <SectionHeading title="Human Approval Gate" rightLabel={`RUN #${primaryRun.id}`} />
              {incident.status !== "RESOLVED" && primaryRun.state === "AWAITING_OK" ? (
                <>
                  <div>
                    <label className="micro-label mb-1 block">Approver Email (Allow-List)</label>
                    <input
                      value={approver}
                      onChange={(e) => setApprover(e.target.value)}
                      className="editorial-input w-full"
                    />
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {primaryRun.exact_restore_allowed ? (
                      <LiquidGlassButton
                        onClick={() => handleApprove("restore", false)}
                        variant="accent"
                        size="sm"
                      >
                        Approve revert
                      </LiquidGlassButton>
                    ) : (
                      <LiquidGlassButton
                        onClick={() => handleApprove("disable", false)}
                        variant="accent"
                        size="sm"
                      >
                        Disable flag
                      </LiquidGlassButton>
                    )}

                    {conflictOverrideNeeded ? (
                      <LiquidGlassButton
                        onClick={() => handleApprove("restore", true)}
                        variant="accent"
                        size="sm"
                      >
                        Confirm conflict override
                      </LiquidGlassButton>
                    ) : null}

                    <LiquidGlassButton onClick={handleDismiss} variant="dark" size="sm">
                      Dismiss
                    </LiquidGlassButton>
                  </div>
                </>
              ) : (
                <div className="flex items-center justify-between gap-2 text-base text-[var(--muted)]">
                  <span>
                    Run #{primaryRun.id} is <strong className="text-[var(--ink)]">{primaryRun.state}</strong> — no approval action required.
                  </span>
                  <StateBadge state={primaryRun.state} />
                </div>
              )}

              {actionMsg ? (
                <p className="border-l-2 border-[var(--accent)] bg-[var(--accent-soft)] p-2.5 text-xs text-[var(--ink)]">
                  {actionMsg}
                </p>
              ) : null}
            </section>
          ) : null}
        </div>
      </div>
    </div>
  );
}
