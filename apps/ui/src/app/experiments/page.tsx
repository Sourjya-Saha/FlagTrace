"use client";

import useSWR from "swr";
import { swrFetcher } from "@/lib/api";
import type { ExperimentLensOut } from "@/lib/types";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";
import { StateBadge } from "@/components/StateBadge";

export default function ExperimentsPage() {
  const { data: experiments, error } = useSWR<ExperimentLensOut[]>("/experiments", swrFetcher, {
    refreshInterval: 5000,
  });

  return (
    <div className="space-y-8">
      <PageHeader
        title="Experiment Reliability"
        subtitle="Per-variation reliability alongside Flagsmith experiments. Conversion is shown only if supplied."
      />

      {error ? (
        <div className="border-l-2 border-[var(--accent)] bg-[var(--accent-soft)] p-4 text-sm text-[var(--ink)]">
          Failed to load experiments.
        </div>
      ) : null}

      <div className="space-y-8">
        {(experiments ?? []).map((exp) => (
          <section key={`${exp.environment}-${exp.flag}`}>
            <SectionHeading
              title={`${exp.flag} (${exp.environment})`}
              rightLabel={`GUARDRAIL: ${exp.guardrail.toUpperCase()}`}
            />

            <p className="mb-3 border-l-2 border-[var(--accent)] bg-[var(--surface)] px-3 py-2 text-xs text-[var(--ink)]">
              <strong>Recommendation:</strong> {exp.recommendation}
            </p>

            <div className="pixel-panel overflow-x-auto">
              <table className="w-full text-left text-base">
                <thead className="border-b-2 border-[var(--hairline)] bg-[#050312]/40">
                  <tr className="micro-label">
                    <th className="px-4 py-3">Variation</th>
                    <th className="px-3 py-3">Samples (n)</th>
                    <th className="px-3 py-3">Error Rate</th>
                    <th className="px-3 py-3">P(worse)</th>
                    <th className="px-3 py-3">p95 Latency</th>
                    <th className="px-3 py-3">Conversion</th>
                    <th className="px-3 py-3">Status</th>
                    <th className="px-4 py-3">Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--hairline)] text-[var(--ink)]">
                  {exp.variations.map((v) => (
                    <tr key={v.variation} className="table-row-hover">
                      <td className="table-serif px-4 py-3">
                        {v.variation} {v.is_control ? "(control)" : ""}
                      </td>
                      <td className="tabular-nums px-3 py-3">{v.n}</td>
                      <td className="tabular-nums px-3 py-3">
                        {v.error_rate !== null ? `${(v.error_rate * 100).toFixed(2)}%` : "—"}
                      </td>
                      <td className="tabular-nums px-3 py-3 font-serif text-xs text-[var(--accent)]">
                        {v.p_worse !== null ? v.p_worse.toFixed(3) : "—"}
                      </td>
                      <td className="tabular-nums px-3 py-3">
                        {v.p95_latency_ms !== null ? `${v.p95_latency_ms.toFixed(0)} ms` : "—"}
                      </td>
                      <td className="tabular-nums px-3 py-3">
                        {v.conversion_rate !== null
                          ? `${(v.conversion_rate * 100).toFixed(1)}%`
                          : "not supplied"}
                      </td>
                      <td className="px-3 py-3">
                        <StateBadge state={v.reliability_status} />
                      </td>
                      <td className="px-4 py-3 text-[var(--muted)]">{v.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
