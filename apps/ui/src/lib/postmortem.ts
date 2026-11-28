import type { IncidentDetailOut } from "./types";

/**
 * Render an evidence-backed Markdown postmortem from recorded FlagTrace data.
 * Never invents a root cause and explicitly lists missing information.
 */
export function toMarkdown(incident: IncidentDetailOut): string {
  const lines: string[] = [];
  lines.push(`# Incident #${incident.id}: ${incident.title} (${incident.env})`);
  lines.push(
    `Status: ${incident.status} | Opened: ${incident.opened_at} | Closed: ${incident.closed_at ?? "open"} | Causality: not established`
  );
  lines.push("");

  lines.push("## Timeline");
  const timelineRows: Array<{ ts: string; line: string }> = [];

  for (const ext of incident.external_events) {
    timelineRows.push({
      ts: ext.ts,
      line: `- \`${ext.ts}\` **${ext.kind}** ${ext.service} \`${ext.ref}\` by ${ext.actor}`,
    });
  }
  for (const run of incident.runs) {
    if (run.source_ts) {
      timelineRows.push({
        ts: run.source_ts,
        line: `- \`${run.source_ts}\` **flag** \`${run.flag}\` ${run.change_summary || run.event_action || "updated"} by ${run.actor ?? "unknown"} [provenance: ${run.before_snapshot?.provenance ?? "unknown"}, completeness: ${run.before_snapshot?.completeness ?? "unknown"}]`,
      });
    }
  }
  for (const tr of incident.transitions) {
    timelineRows.push({
      ts: tr.created_at,
      line: `- \`${tr.created_at}\` **state** ${tr.from_state} -> ${tr.to_state} by ${tr.actor} (policy v${tr.policy_version})${tr.reason ? ` — ${tr.reason}` : ""}`,
    });
  }
  for (const app of incident.approvals) {
    timelineRows.push({
      ts: app.ts,
      line: `- \`${app.ts}\` **approval** ${app.decision} (${app.strategy}) by ${app.approver} via ${app.channel}`,
    });
  }
  for (const rec of incident.recoveries) {
    timelineRows.push({
      ts: rec.created_at,
      line: `- \`${rec.created_at}\` **recovery** ${rec.strategy}: ${rec.result} (config_verified=${rec.config_verified}, health_verified=${rec.health_verified ?? "pending"})`,
    });
  }

  timelineRows.sort((a, b) => a.ts.localeCompare(b.ts));
  if (timelineRows.length === 0) {
    lines.push("- No timeline events recorded.");
  } else {
    for (const row of timelineRows) {
      lines.push(row.line);
    }
  }
  lines.push("");

  lines.push("## Suspects Considered");
  if (incident.suspects.length === 0) {
    lines.push("- No sufficiently supported suspect recorded.");
  } else {
    for (const s of incident.suspects) {
      const pw = s.p_worse !== null ? `P(worse)=${s.p_worse.toFixed(3)}` : "threshold-based";
      lines.push(
        `- **${s.label}** (${s.kind}) — score ${s.score.toFixed(1)}/100 (heuristic, not a probability), ${pw}, ${s.reading}`
      );
    }
  }
  lines.push("");

  if (incident.triage) {
    lines.push(
      `## AI Triage Brief (${incident.triage.model}, ${incident.triage.source_mode}, read-only)`
    );
    lines.push(`- Code path: ${incident.triage.code_path}`);
    lines.push(`- Fault mechanism: ${incident.triage.fault_mechanism}`);
    lines.push(`- Blast radius & red herrings: ${incident.triage.blast_radius}`);
    lines.push(`- Conflict & safety: ${incident.triage.conflict_status}`);
    lines.push(`- Recommended human action: ${incident.triage.recommendation}`);
    lines.push("");
  }

  if (incident.fix_proposal) {
    lines.push(
      `## Sandbox Fix Proposal (${incident.fix_proposal.status}, verify_passed=${incident.fix_proposal.verify_passed})`
    );
    lines.push(`- Target file: \`${incident.fix_proposal.target_file}\``);
    lines.push(`- Repro: ${incident.fix_proposal.repro_output}`);
    lines.push(`- Verification: ${incident.fix_proposal.verify_output}`);
    if (incident.fix_proposal.applied_by) {
      lines.push(`- Approved by: ${incident.fix_proposal.applied_by}`);
    }
    lines.push("```diff");
    lines.push(incident.fix_proposal.patch_diff);
    lines.push("```");
    lines.push("");
  }

  lines.push("## Missing Information");
  const missing: string[] = [];
  if (!incident.before_snapshot || incident.before_snapshot.provenance === "unknown") {
    missing.push("Before-state snapshot provenance is unknown.");
  } else if (incident.before_snapshot.completeness !== "COMPLETE") {
    missing.push(`Before-state snapshot completeness is ${incident.before_snapshot.completeness}.`);
  }
  if (incident.attribution_coverage === null) {
    missing.push("Attribution coverage metric unavailable.");
  } else if (incident.attribution_coverage < 0.9) {
    missing.push(`Low attribution coverage (${(incident.attribution_coverage * 100).toFixed(1)}%).`);
  }
  if (incident.assessments.some((a) => a.verdict === "BLIND")) {
    missing.push("Telemetry gaps (BLIND assessments) occurred during observation.");
  }
  if (missing.length === 0) {
    lines.push("- None");
  } else {
    for (const m of missing) {
      lines.push(`- ${m}`);
    }
  }

  return lines.join("\n");
}
