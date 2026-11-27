"use client";

import { useEffect, useState } from "react";
import useSWR from "swr";
import { apiPost, swrFetcher } from "@/lib/api";
import LiquidGlassButton from "@/components/LiquidGlassButton";
import { PageHeader } from "@/components/PageHeader";
import { SectionHeading } from "@/components/SectionHeading";

interface PolicyDoc {
  version: number;
  raw_yaml: string;
}

interface ValidateRes {
  valid: boolean;
  version: number | null;
  errors: string[];
  guardrail_count: number;
  rollout_count: number;
}

export default function PolicyPage() {
  const { data: policy } = useSWR<PolicyDoc>("/policy", swrFetcher);
  const [yamlText, setYamlText] = useState("");
  const [result, setResult] = useState<ValidateRes | null>(null);

  useEffect(() => {
    if (policy?.raw_yaml && !yamlText) {
      setYamlText(policy.raw_yaml);
    }
  }, [policy, yamlText]);

  async function handleValidate() {
    const res = await apiPost<ValidateRes>("/policy/validate", { yaml_content: yamlText });
    setResult(res);
  }

  return (
    <div className="space-y-8">
      <PageHeader
        title="Policy Configuration"
        subtitle="Validate SLIs, Bayesian thresholds, approver allow-lists, and rollout ladders."
      >
        <LiquidGlassButton onClick={handleValidate} variant="accent" size="sm">
          Validate YAML
        </LiquidGlassButton>
      </PageHeader>

      {result ? (
        <div
          className={`border-l-2 p-4 text-xs ${
            result.valid
              ? "border-emerald-600 bg-[var(--surface)] text-[var(--ink)]"
              : "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--ink)]"
          }`}
        >
          {result.valid ? (
            <p className="font-semibold">
              Valid policy v{result.version} ({result.guardrail_count} guardrails,{" "}
              {result.rollout_count} rollouts).
            </p>
          ) : (
            <ul className="list-disc space-y-1 pl-4">
              {result.errors.map((err, i) => (
                <li key={i}>{err}</li>
              ))}
            </ul>
          )}
        </div>
      ) : null}

      <section>
        <SectionHeading title="flagtrace.yaml" rightLabel="POLICY-AS-CODE" />
        <textarea
          value={yamlText}
          onChange={(e) => setYamlText(e.target.value)}
          rows={24}
          className="pixel-panel w-full border-t-4 border-t-[#7c6af2] p-4 font-mono text-sm text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none"
        />
      </section>
    </div>
  );
}
