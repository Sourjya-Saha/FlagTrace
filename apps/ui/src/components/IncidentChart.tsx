"use client";

import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { IncidentSeriesOut } from "@/lib/types";

const VARIANT_COLORS: Record<string, string> = {
  v1: "#94A3B8",
  v2: "#E879F9",
  control: "#94A3B8",
  treatment: "#E879F9",
};

const MARKER_COLORS: Record<string, string> = {
  flag_change: "#E879F9",
  deploy: "#38BDF8",
  breach: "#E879F9",
  revert: "#34D399",
  recovery: "#34D399",
  conflict: "#F59E0B",
};

export function IncidentChart({ data }: { data: IncidentSeriesOut }) {
  if (data.telemetry_status === "BLIND" || data.series.length === 0) {
    return (
      <div className="pixel-panel flex h-64 items-center justify-center border-t-4 border-t-[var(--accent)] p-4 text-center text-base text-[var(--ink)]">
        Telemetry BLIND — no Prometheus series points returned for this window. Silence is never treated as healthy.
      </div>
    );
  }

  const timeMap = new Map<string, Record<string, string | number>>();
  for (const s of data.series) {
    for (const pt of s.points) {
      const label = new Date(pt.ts).toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
      const existing = timeMap.get(label) ?? { time: label };
      existing[s.variant] = Number((pt.value * 100).toFixed(2));
      timeMap.set(label, existing);
    }
  }
  const chartData = Array.from(timeMap.values());
  const variants = data.series.map((s) => s.variant);

  return (
    <div className="pixel-panel h-72 w-full border-t-4 border-t-[#7c6af2] p-4">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={chartData} margin={{ top: 12, right: 20, left: 0, bottom: 5 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#272436" />
          <XAxis dataKey="time" stroke="#9A95AB" fontSize={11} />
          <YAxis stroke="#9A95AB" fontSize={11} unit="%" />
          <Tooltip
            contentStyle={{
              backgroundColor: "#0A090F",
              borderColor: "#272436",
              color: "#FFFFFF",
              fontSize: 12,
              borderRadius: 0,
            }}
          />
          <Legend />
          {variants.map((v, idx) => (
            <Line
              key={v}
              type="monotone"
              dataKey={v}
              stroke={VARIANT_COLORS[v] ?? (idx === 0 ? "#9F8FAE" : "#D41F5E")}
              strokeWidth={2}
              dot={false}
            />
          ))}
          {data.markers.map((m, idx) => {
            const label = new Date(m.ts).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            });
            return (
              <ReferenceLine
                key={`${m.kind}-${idx}`}
                x={label}
                stroke={MARKER_COLORS[m.kind] ?? "#FFFFFF"}
                strokeDasharray="4 4"
                label={{ value: m.label, fill: "#FFFFFF", fontSize: 10, position: "top" }}
              />
            );
          })}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
