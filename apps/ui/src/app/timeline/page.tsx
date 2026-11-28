"use client";

import { useState } from "react";
import useSWR from "swr";
import { apiPost, swrFetcher } from "@/lib/api";
import type { EventListResponse } from "@/lib/types";
import LiquidGlassButton from "@/components/LiquidGlassButton";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";
import { StateBadge } from "@/components/StateBadge";

export default function TimelinePage() {
  const { data, mutate } = useSWR<EventListResponse>("/events?limit=100", swrFetcher, {
    refreshInterval: 3000,
  });
  const [service, setService] = useState("checkout-service");
  const [ref, setRef] = useState("release-2026.11.27");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  async function recordDeploy(e: React.FormEvent) {
    e.preventDefault();
    setStatusMsg(null);
    await apiPost("/external-events", {
      kind: "deploy",
      service,
      env: "production",
      ref,
      actor: "dashboard",
    });
    setStatusMsg(`Recorded deploy ${service} (${ref})`);
    await mutate();
  }

  const items = [
    ...(data?.events ?? []).map((ev) => ({
      key: `flag-${ev.id}`,
      ts: ev.source_ts || ev.received_at,
      kind: "FLAG",
      title: `${ev.flag} (${ev.env}) — ${ev.action}`,
      actor: ev.actor,
      meta: `source: ${ev.source}`,
      badge: ev.snapshots[0]?.completeness ?? "UNKNOWN",
    })),
    ...(data?.external_events ?? []).map((ext) => ({
      key: `ext-${ext.id}`,
      ts: ext.ts,
      kind: ext.kind.toUpperCase(),
      title: `${ext.service} (${ext.env}) — ${ext.ref}`,
      actor: ext.actor,
      meta: "external event",
      badge: "COMPLETE",
    })),
  ].sort((a, b) => b.ts.localeCompare(a.ts));

  return (
    <div className="space-y-8">
      <PageHeader
        title="Unified Timeline"
        subtitle="Flagsmith changes and CI/CD deploy events recorded on one chronological ledger."
      >
        <form onSubmit={recordDeploy} className="flex flex-wrap items-end gap-3">
          <input
            value={service}
            onChange={(e) => setService(e.target.value)}
            placeholder="service"
            className="editorial-input w-28"
          />
          <input
            value={ref}
            onChange={(e) => setRef(e.target.value)}
            placeholder="release ref"
            className="editorial-input w-40"
          />
          <LiquidGlassButton type="submit" variant="accent" size="sm">
            Record deploy
          </LiquidGlassButton>
        </form>
      </PageHeader>

      {statusMsg ? (
        <p className="border-l-2 border-[var(--ink)] bg-[var(--surface)] p-3 text-xs text-[var(--ink)]">
          {statusMsg}
        </p>
      ) : null}

      <section>
        <SectionHeading title="Chronological Ledger" rightLabel={`${items.length} EVENTS`} />
        <div className="pixel-panel divide-y divide-[var(--hairline)]">
          {items.map((item) => (
            <div
              key={item.key}
              className="table-row-hover flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 text-lg"
            >
              <div className="flex items-center gap-4">
                <span className="tabular-nums font-mono text-base text-[var(--muted)]">
                  {new Date(item.ts).toLocaleString()}
                </span>
                <span className="micro-label border-2 border-[rgba(145,107,191,0.5)] bg-[#090814] px-2 py-0.5 text-[var(--ink)]">
                  {item.kind}
                </span>
                <span className="table-serif">{item.title}</span>
              </div>
              <div className="flex items-center gap-4 text-base text-[var(--muted)]">
                <span>by {item.actor}</span>
                <span>{item.meta}</span>
                <StateBadge state={item.badge} />
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
