"use client";

import { useState } from "react";
import useSWR from "swr";
import { ApiError, apiPost, swrFetcher } from "@/lib/api";
import type { PreflightResultOut, RolloutOut } from "@/lib/types";
import LiquidGlassButton from "@/components/LiquidGlassButton";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";
import { StateBadge } from "@/components/StateBadge";

export default function RolloutsPage() {
  const { data: rollouts, mutate } = useSWR<RolloutOut[]>("/rollouts", swrFetcher, {
    refreshInterval: 3000,
  });
  const [flag, setFlag] = useState("new_checkout");
  const [preflight, setPreflight] = useState<PreflightResultOut | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function runPreflight() {
    setMsg(null);
    const res = await apiPost<PreflightResultOut>("/preflight", {
      flag,
      env: "production",
      variation: "v2",
      to_percent: 5,
    });
    setPreflight(res);
  }

  async function startRollout() {
    setMsg(null);
    try {
      await apiPost("/rollouts", {
        flag,
        env: "production",
        variation: "v2",
        started_by: "dashboard",
        skip_warnings: true,
      });
      setMsg("Guarded rollout started.");
      await mutate();
    } catch (err) {
      setMsg(
        err instanceof ApiError ? `Error ${err.status}: ${JSON.stringify(err.body)}` : "Failed to start."
      );
    }
  }

  async function rolloutAction(id: number, action: "pause" | "resume" | "abort") {
    await apiPost(`/rollouts/${id}/${action}`, { actor: "dashboard" });
    await mutate();
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Guarded Rollouts"
        subtitle="FlagTrace applies each rollout stage via Flagsmith Admin API and pauses on guardrail breach."
      >
        <input
          value={flag}
          onChange={(e) => setFlag(e.target.value)}
          className="editorial-input w-36 font-mono"
        />
        <LiquidGlassButton onClick={runPreflight} variant="dark" size="sm">
          Run preflight
        </LiquidGlassButton>
        <LiquidGlassButton onClick={startRollout} variant="accent" size="sm">
          Start rollout
        </LiquidGlassButton>
      </PageHeader>

      {msg ? (
        <p className="border-l-2 border-[var(--ink)] bg-[var(--surface)] p-3 text-xs text-[var(--ink)]">
          {msg}
        </p>
      ) : null}

      {preflight ? (
        <section className="pixel-panel border-t-4 border-t-[#7c6af2] p-4 space-y-3 text-base">
          <div className="flex items-center justify-between">
            <span className="section-heading">
              Advisory Preflight ({preflight.flag} → {preflight.target_percentage}%)
            </span>
            <StateBadge state={preflight.can_proceed ? "HEALTHY" : "BREACHED"} />
          </div>
          <p className="text-[var(--muted)]">{preflight.advisory_note}</p>
          <div className="grid gap-3 md:grid-cols-2">
            {preflight.checks.map((c) => (
              <div key={c.check} className="border-2 border-[var(--hairline)] bg-[#06050e]/85 p-2.5">
                <span className="micro-label text-[var(--ink)]">{c.check}: </span>
                <span className={c.passed ? "text-emerald-400" : "text-[var(--accent)]"}>
                  {c.message}
                </span>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <section className="space-y-6">
        <SectionHeading title="Rollout Ladders" rightLabel={`${(rollouts ?? []).length} RUNS`} />
        {(rollouts ?? []).map((r) => (
          <div
            key={r.id}
            className="pixel-panel border-t-4 border-t-[#e879f9] p-4 space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b-2 border-[var(--hairline)] pb-3">
              <div className="flex items-center gap-3">
                <span className="table-serif">
                  Rollout #{r.id}: {r.flag} ({r.variation})
                </span>
                <StateBadge state={r.state} />
              </div>
              <div className="flex items-center gap-2">
                <LiquidGlassButton
                  onClick={() => rolloutAction(r.id, "pause")}
                  variant="dark"
                  size="sm"
                >
                  Pause
                </LiquidGlassButton>
                <LiquidGlassButton
                  onClick={() => rolloutAction(r.id, "resume")}
                  variant="dark"
                  size="sm"
                >
                  Resume
                </LiquidGlassButton>
                <LiquidGlassButton
                  onClick={() => rolloutAction(r.id, "abort")}
                  variant="accent"
                  size="sm"
                >
                  Abort
                </LiquidGlassButton>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
              {r.stages.map((st) => (
                <div
                  key={st.id}
                  className="flex items-center justify-between border-2 border-[var(--hairline)] bg-[#06050e]/85 px-3 py-2.5 text-base"
                >
                  <span className="font-mono font-semibold text-[var(--ink)]">
                    Stage {st.stage_idx + 1}: {st.percentage}%
                  </span>
                  <StateBadge state={st.state} />
                </div>
              ))}
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}
