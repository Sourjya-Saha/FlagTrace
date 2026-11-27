"use client";

import Link from "next/link";
import { use } from "react";
import useSWR from "swr";
import { swrFetcher } from "@/lib/api";
import type { FlagExplorerItemOut, FlagHistoryOut } from "@/lib/types";
import LiquidGlassButton from "@/components/LiquidGlassButton";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";
import { StateBadge } from "@/components/StateBadge";

export default function FlagExplorerPage({ params }: { params: Promise<{ flag: string }> }) {
  const { flag } = use(params);
  const { data: flags } = useSWR<FlagExplorerItemOut[]>("/flags", swrFetcher, {
    refreshInterval: 5000,
  });
  const { data: history } = useSWR<FlagHistoryOut>(`/flags/${flag}/history`, swrFetcher, {
    refreshInterval: 3000,
  });

  return (
    <div className="space-y-8">
      <PageHeader
        title={`Flag Explorer ${flag}`}
        subtitle="Provenance-tracked snapshots and SHA-256 hash chain per change."
      />

      <div className="flex flex-wrap gap-2.5">
        {(flags ?? []).map((f) => (
          <Link key={`${f.env}-${f.flag}`} href={`/flags/${f.flag}`}>
            <LiquidGlassButton
              as="div"
              variant={f.flag === flag ? "accent" : "dark"}
              size="sm"
            >
              {f.flag} ({f.env})
            </LiquidGlassButton>
          </Link>
        ))}
      </div>

      <section>
        <SectionHeading title="Snapshot History" rightLabel={`FLAG: ${flag.toUpperCase()}`} />
        <div className="space-y-4">
          {(history?.events ?? []).map((ev) => (
            <div
              key={ev.id}
              className="pixel-panel border-t-4 border-t-[#7c6af2] p-4 text-base space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b-2 border-[var(--hairline)] pb-2">
                <div className="flex items-center gap-3">
                  <span className="micro-label">EVENT #{ev.id}</span>
                  <span className="table-serif">{ev.action}</span>
                  <span className="text-[var(--muted)]">by {ev.actor}</span>
                </div>
                <span className="text-[var(--muted)]">
                  {new Date(ev.source_ts || ev.received_at).toLocaleString()} · {ev.source}
                </span>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                {ev.snapshots.map((snap) => (
                  <div key={snap.id} className="border-2 border-[var(--hairline)] bg-[#06050e]/85 p-3">
                    <div className="mb-1 flex items-center justify-between">
                      <span className="micro-label text-[var(--ink)]">{snap.phase}</span>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-[var(--muted)]">{snap.provenance}</span>
                        <StateBadge state={snap.completeness} />
                      </div>
                    </div>
                    <p className="font-mono text-xs text-[var(--muted)]">
                      hash: {snap.state_hash}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
