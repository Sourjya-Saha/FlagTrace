"use client";

const POSITIVE_STATES = new Set(["HEALTHY", "OK", "RESOLVED", "COMPLETE", "COMPLETED", "CONTROL"]);
const ALERT_STATES = new Set([
  "BREACHED",
  "WORSE",
  "AWAITING_OK",
  "AWAITING_APPROVAL",
  "OPEN",
  "ESCALATED",
  "CONFLICT",
  "ABORTED",
]);

function formatStateLabel(raw: string): string {
  const clean = raw.trim().replace(/_/g, " ").toLowerCase();
  if (!clean) return "";
  return clean.charAt(0).toUpperCase() + clean.slice(1);
}

export function StateBadge({ state }: { state: string }) {
  const key = state.toUpperCase();
  const label = formatStateLabel(state);
  const isAlert = ALERT_STATES.has(key);
  const isPositive = POSITIVE_STATES.has(key);

  const pillClass = isAlert
    ? "border-[#e879f9]/75 bg-[#3b1254]/75 text-[#fae8ff] shadow-[inset_0_1px_0_rgba(255,255,255,0.2)]"
    : isPositive
    ? "border-emerald-400/70 bg-emerald-950/75 text-emerald-200 shadow-[inset_0_1px_0_rgba(255,255,255,0.2)]"
    : "border-slate-400/50 bg-slate-900/75 text-slate-200 shadow-[inset_0_1px_0_rgba(255,255,255,0.15)]";

  const dotClass = isAlert
    ? "bg-[#e879f9] shadow-[0_0_6px_#e879f9]"
    : isPositive
    ? "bg-emerald-400 shadow-[0_0_6px_#34d399]"
    : "bg-slate-400";

  return (
    <span
      className={`inline-flex w-fit items-center gap-2 whitespace-nowrap rounded-none border-2 px-2.5 py-1 font-serif text-[10px] tracking-wide ${pillClass}`}
    >
      <span className={`h-1.5 w-1.5 flex-shrink-0 ${dotClass}`} />
      <span>{label}</span>
    </span>
  );
}
