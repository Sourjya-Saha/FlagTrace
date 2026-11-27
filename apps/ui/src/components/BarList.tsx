"use client";

export interface BarListItem {
  label: string;
  value: number;
  formattedValue?: string;
  isHighlight?: boolean;
}

export function BarList({ items }: { items: BarListItem[] }) {
  const maxVal = Math.max(...items.map((i) => Number(i.value) || 0), 100);

  return (
    <div className="space-y-3.5">
      {items.map((item, idx) => {
        const pct = Math.max(0, Math.min(100, Math.round((item.value / maxVal) * 100)));
        const highlight = item.isHighlight ?? idx === 0;
        return (
          <div key={idx} className="flex items-center gap-3 font-sans text-xs">
            <span className="w-36 truncate text-[13px] text-[var(--ink)]" title={item.label}>
              {item.label}
            </span>
            <div className="relative h-2.5 flex-1 overflow-hidden bg-[var(--hairline)]">
              <div
                className="h-full transition-all duration-300"
                style={{
                  width: `${pct}%`,
                  backgroundColor: highlight ? "var(--accent)" : "var(--bar-dark)",
                }}
              />
            </div>
            <span className="tabular-nums w-16 text-right text-xs font-bold text-[var(--ink)]">
              {item.formattedValue ?? item.value.toFixed(1)}
            </span>
          </div>
        );
      })}
    </div>
  );
}
