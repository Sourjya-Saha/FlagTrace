import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EvidencePanel } from "@/components/EvidencePanel";
import { FlagsmithCopilot } from "@/components/FlagsmithCopilot";
import { RecoveryDiff } from "@/components/RecoveryDiff";
import { StateBadge } from "@/components/StateBadge";
import { TriagePanel } from "@/components/TriagePanel";
import { toMarkdown } from "@/lib/postmortem";
import type { IncidentDetailOut } from "@/lib/types";

describe("FlagTrace UI Components", () => {
  it("renders StateBadge with clean sentence-case state", () => {
    render(<StateBadge state="awaiting_ok" />);
    expect(screen.getByText("Awaiting ok")).toBeInTheDocument();
  });

  it("renders EvidencePanel with causality disclaimer and coverage", () => {
    render(
      <EvidencePanel
        assessments={[
          {
            id: 1,
            run_id: 10,
            sli: "error_rate",
            variant: "v2",
            n: 3612,
            errors: 245,
            value: 0.068,
            control_n: 3610,
            control_errors: 14,
            control_value: 0.0039,
            p_worse: 0.999,
            verdict: "BREACHED",
            coverage: 0.992,
            window: "5m",
            reason: "3 consecutive looks",
            created_at: "2026-11-27T14:04:11Z",
          },
        ]}
        attributionCoverage={0.992}
        grafanaUrl="http://localhost:3001/explore"
      />
    );
    expect(screen.getByText(/Causality not established/i)).toBeInTheDocument();
    expect(screen.getByText(/99\.2%/)).toBeInTheDocument();
    expect(screen.getByText("0.999")).toBeInTheDocument();
  });

  it("renders RecoveryDiff 3-way conflict view", () => {
    render(
      <RecoveryDiff
        beforeSnapshot={{
          id: 1,
          event_id: 1,
          env: "production",
          flag: "new_checkout",
          phase: "before",
          state_json: { enabled: true, v2: 0 },
          state_hash: "aaaa1111bbbb2222",
          provenance: "webhook_previous",
          completeness: "COMPLETE",
          age_s: 0,
          chain_note: null,
          created_at: "2026-11-27T14:02:11Z",
        }}
        afterSnapshot={null}
        currentSnapshot={{ enabled: true, v2: 50, segment: "beta" }}
        conflict={{
          detail: "segment override edited after breach",
          expected_hash: "abc123",
          current_hash: "xyz789",
          before_state: { enabled: true, v2: 0 },
          after_state: { enabled: true, v2: 50 },
          current_state: { enabled: true, v2: 50, segment: "beta" },
          options: ["reconcile"],
        }}
        hasConflict={true}
      />
    );
    expect(screen.getByText(/Rollback blocked/i)).toBeInTheDocument();
    expect(screen.getByText("Conflict")).toBeInTheDocument();
  });

  it("exports honest Markdown postmortem matching snapshot structure", () => {
    const incident: IncidentDetailOut = {
      id: 42,
      env: "production",
      title: "checkout 5xx spike",
      opened_at: "2026-11-27T14:04:11Z",
      closed_at: "2026-11-27T14:06:21Z",
      status: "RESOLVED",
      resolution: "restored",
      summary: null,
      causality_note: "Causality not established",
      grafana_url: null,
      has_conflict: false,
      latest_conflict: null,
      approval_expires_at: null,
      attribution_coverage: 0.992,
      runs: [
        {
          id: 77,
          event_id: 121,
          incident_id: 42,
          guardrail: "checkout-health",
          env: "production",
          flag: "new_checkout",
          control: "v1",
          variant: "v2",
          state: "RESOLVED",
          policy_version: 3,
          looks: 3,
          consecutive_breaches: 3,
          notified: true,
          reason: null,
          actor: "priya@example.com",
          event_action: "updated",
          source_ts: "2026-11-27T14:02:11Z",
          change_summary: "0% -> 50% v2",
          restore_preview: "v2 -> 0%",
          evidence_summary: "6.8% vs 0.4%",
          attribution_coverage: 0.992,
          approval_expires_at: null,
          has_conflict: false,
          started_at: "2026-11-27T14:02:12Z",
          ended_at: "2026-11-27T14:06:21Z",
          updated_at: "2026-11-27T14:06:21Z",
          exact_restore_allowed: true,
          before_snapshot: {
            id: 1,
            event_id: 121,
            env: "production",
            flag: "new_checkout",
            phase: "before",
            state_json: {},
            state_hash: "abc",
            provenance: "webhook_previous",
            completeness: "COMPLETE",
            age_s: 0,
            chain_note: null,
            created_at: "2026-11-27T14:02:11Z",
          },
          after_snapshot: null,
          latest_assessments: [],
          suspects: [],
          alternatives_summary: [],
          grafana_url: null,
          causality_note: "Causality not established",
        },
      ],
      suspects: [
        {
          id: 1,
          incident_id: 42,
          event_id: 121,
          external_event_id: null,
          label: "new_checkout 0% -> 50%",
          kind: "flag",
          score: 84.5,
          p_worse: 0.999,
          proximity: 0.82,
          exposure: 0.5,
          reading: "Likely contributor",
          reasons_json: ["P(worse)=0.999"],
          alternatives_json: [],
          causality_note: "Causality not established",
        },
      ],
      assessments: [],
      approvals: [],
      recoveries: [],
      transitions: [],
      before_snapshot: {
        id: 1,
        event_id: 121,
        env: "production",
        flag: "new_checkout",
        phase: "before",
        state_json: {},
        state_hash: "abc",
        provenance: "webhook_previous",
        completeness: "COMPLETE",
        age_s: 0,
        chain_note: null,
        created_at: "2026-11-27T14:02:11Z",
      },
      after_snapshot: null,
      current_snapshot: null,
      external_events: [],
    };

    const md = toMarkdown(incident);
    expect(md).toContain("# Incident #42: checkout 5xx spike (production)");
    expect(md).toContain("Causality: not established");
    expect(md).toContain("## Timeline");
    expect(md).toContain("## Suspects Considered");
    expect(md).toContain("## Missing Information");
    expect(md).toContain("- None");
  });

  it("renders TriagePanel with read-only badge and triage brief", () => {
    render(
      <TriagePanel
        status="OPEN"
        triage={{
          id: 1,
          incident_id: 42,
          run_id: 77,
          model: "gpt-4o-mini",
          source_mode: "openai+flagsmith-api",
          code_path: "apps/checkout-service/backend/checkout_backend/main.py:258 (checkout)",
          fault_mechanism: "v2 guest currency resolution triggers TypeError when currency_info is None",
          blast_radius: "50% checkout traffic; promo_banner only runs on GET /storefront",
          conflict_status: "No conflict; COMPLETE snapshot available",
          recommendation: "Approve revert of new_checkout v2 -> 0%",
          evidence_refs: ["apps/checkout-service/backend/checkout_backend/main.py:258"],
          red_herrings: [],
          slack_notified: false,
          created_at: "2026-11-28T10:00:00Z",
          updated_at: "2026-11-28T10:00:00Z",
        }}
      />
    );
    expect(screen.getByText(/READ-ONLY AGENT · 0 WRITE PERMS/i)).toBeInTheDocument();
    expect(screen.getByText(/promo_banner only runs on GET \//i)).toBeInTheDocument();
    expect(screen.getByText(/Approve revert of new_checkout/i)).toBeInTheDocument();
  });

  it("renders TriagePanel sandbox fix proposal and postmortem diff", () => {
    const onApproveFix = vi.fn();
    render(
      <TriagePanel
        status="OPEN"
        approver="srinjoy356@gmail.com"
        onApproveFix={onApproveFix}
        fixProposal={{
          id: 9,
          incident_id: 42,
          run_id: 77,
          model: "nvidia/nemotron",
          target_file: "apps/checkout-service/backend/checkout_backend/payment_processor.py",
          patch_diff: "--- a/payment_processor.py\n+++ b/payment_processor.py\n@@ -74 +74 @@\n- return str(currency_info[\"symbol\"])\n+ return \"$\" if currency_info is None else str(currency_info.get(\"symbol\", \"$\"))",
          repro_output: "guest v2 status=500 (TypeError)",
          verify_output: "guest v2 status=200\npytest: 1 passed",
          verify_passed: true,
          status: "PROPOSED",
          applied_by: null,
          applied_at: null,
          created_at: "2026-11-28T10:00:00Z",
          updated_at: "2026-11-28T10:00:00Z",
        }}
      />
    );
    expect(screen.getByText(/AUTONOMOUS SANDBOX FIX PROPOSAL/i)).toBeInTheDocument();
    expect(screen.getByText(/SANDBOX PYTEST PASSED/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Approve Fix Patch/i }));
    expect(onApproveFix).toHaveBeenCalledTimes(1);
  });

  it("renders FlagsmithCopilot and shows human approval gate for proposals", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          kind: "proposal",
          model: "nvidia/nemotron",
          summary: "Enable promo_banner in production",
          answer_markdown: "Proposed enabling promo_banner in production.",
          requires_approval: true,
          action_type: "toggle_flag",
          env: "production",
          flag: "promo_banner",
          params: { enabled: true },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    render(<FlagsmithCopilot />);
    fireEvent.click(screen.getByRole("button", { name: "Enable promo_banner in production" }));

    await waitFor(() => {
      expect(screen.getByText(/REQUIRES HUMAN APPROVAL/i)).toBeInTheDocument();
    });
    expect(
      screen.getByRole("button", { name: /Approve & Execute in Flagsmith/i })
    ).toBeInTheDocument();
    fetchMock.mockRestore();
  });
});
