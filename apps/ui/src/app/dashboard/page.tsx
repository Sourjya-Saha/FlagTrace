"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { swrFetcher } from "@/lib/api";
import type { GuardrailsStatusOut, IncidentSummaryOut } from "@/lib/types";
import LiquidGlassButton from "@/components/LiquidGlassButton";
import { FlagsmithCopilot } from "@/components/FlagsmithCopilot";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";
import { StateBadge } from "@/components/StateBadge";

export default function DashboardPage() {
  const { data: incidents, error: incErr } = useSWR<IncidentSummaryOut[]>(
    "/incidents",
    swrFetcher,
    { refreshInterval: 3000 }
  );
  const { data: guardrails } = useSWR<GuardrailsStatusOut>("/guardrails", swrFetcher, {
    refreshInterval: 5000,
  });
  const [filter, setFilter] = useState<"ALL" | "OPEN" | "RESOLVED">("ALL");

  const list = incidents ?? [];
  const filtered = list.filter((inc) => {
    if (filter === "ALL") return true;
    if (filter === "OPEN") return inc.status.toUpperCase() !== "RESOLVED";
    return inc.status.toUpperCase() === "RESOLVED";
  });

  const openCount = list.filter((i) => i.status.toUpperCase() !== "RESOLVED").length;
  const conflictCount = list.filter((i) => i.has_conflict).length;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Reliability Dashboard"
        subtitle="Provenance-aware Flagsmith monitoring, sequential Bayesian evidence, and conflict-safe recovery."
      >
        <LiquidGlassButton
          href="http://localhost:3001"
          target="_blank"
          rel="noreferrer"
          variant="accent"
          size="sm"
        >
          Grafana ↗
        </LiquidGlassButton>
      </PageHeader>

      {/* 3-Column Game HUD KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="pixel-panel border-t-4 border-t-[#7c6af2] px-5 py-4">
          <span className="micro-label mb-2 block">TOTAL INCIDENTS</span>
          <span className="kpi-numeral">{list.length}</span>
          <span className="mt-2 block text-base text-[var(--muted)]">
            Tracked across Flagsmith environments
          </span>
        </div>
        <div className="pixel-panel border-t-4 border-t-[#e879f9] px-5 py-4">
          <span className="micro-label mb-2 block">OPEN / AWAITING ACTION</span>
          <span className="kpi-numeral accent">{openCount}</span>
          <span className="mt-2 block text-base text-[var(--muted)]">
            {conflictCount > 0 ? `${conflictCount} with hash conflict` : "Human-in-the-loop gate"}
          </span>
        </div>
        <div className="pixel-panel border-t-4 border-t-emerald-400 px-5 py-4">
          <span className="micro-label mb-2 block">ACTIVE GUARDRAILS</span>
          <span className="kpi-numeral">{guardrails?.guardrails.length ?? 0}</span>
          <span className="mt-2 block text-base text-[var(--muted)]">
            {guardrails?.guardrails.map((g) => `${g.name} (${g.mode})`).join(", ") || "Loading..."}
          </span>
        </div>
      </div>

      {incErr ? (
        <div className="border-l-2 border-[var(--accent)] bg-[var(--accent-soft)] p-4 text-sm text-[var(--ink)]">
          Failed to reach FlagTrace API. Ensure <code>flagtrace-api</code> is running.
        </div>
      ) : null}

      <FlagsmithCopilot />

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-2.5">
          {(
            [
              { key: "ALL", label: "All" },
              { key: "OPEN", label: "Open" },
              { key: "RESOLVED", label: "Resolved" },
            ] as const
          ).map((item) => (
            <LiquidGlassButton
              key={item.key}
              onClick={() => setFilter(item.key)}
              variant={filter === item.key ? "accent" : "dark"}
              size="sm"
            >
              {item.label}
            </LiquidGlassButton>
          ))}
        </div>
        <span className="micro-label">CAUSALITY: NOT ESTABLISHED</span>
      </div>

      {/* Editorial Incidents Table */}
      <section>
        <SectionHeading title="Recorded Incidents" rightLabel={`${filtered.length} SHOWN`} />

        {filtered.length === 0 ? (
          <div className="pixel-panel p-8 text-center text-lg text-[var(--muted)]">
            No incidents match this filter.
          </div>
        ) : (
          <div className="pixel-panel overflow-x-auto">
            <table className="w-full text-left text-lg">
              <thead className="border-b-2 border-[rgba(145,107,191,0.45)] bg-[#090814]/45">
                <tr className="micro-label">
                  <th className="px-4 py-3">Incident</th>
                  <th className="px-4 py-3">Environment / Flag</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Top Suspect (Heuristic)</th>
                  <th className="px-4 py-3">Opened</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--hairline)]">
                {filtered.map((inc) => (
                  <tr key={inc.id} className="table-row-hover">
                    <td className="px-4 py-3.5">
                      <Link
                        href={`/incidents/${inc.id}`}
                        className="table-serif block hover:text-[var(--accent)]"
                      >
                        #{inc.id} {inc.title}
                      </Link>
                    </td>
                    <td className="px-4 py-3.5 font-mono text-base text-[var(--ink)]">
                      {inc.env} · {inc.flag ?? "—"}
                    </td>
                    <td className="px-4 py-3.5">
                      <div className="flex flex-col items-start gap-1.5">
                        <StateBadge state={inc.status} />
                        {inc.has_conflict ? <StateBadge state="CONFLICT" /> : null}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-[var(--ink)]">
                      {inc.top_suspect ? (
                        <span>
                          <strong>{inc.top_suspect.label}</strong>{" "}
                          <span className="tabular-nums text-[var(--muted)]">
                            ({inc.top_suspect.score.toFixed(1)}/100)
                          </span>
                        </span>
                      ) : (
                        <span className="text-[var(--muted)]">No supported suspect</span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-base text-[var(--muted)]">
                      {new Date(inc.opened_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <Link href={`/incidents/${inc.id}`}>
                        <LiquidGlassButton as="div" variant="accent" size="sm">
                          Inspect
                        </LiquidGlassButton>
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
