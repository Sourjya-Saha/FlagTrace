"use client";

import { useState } from "react";
import { ApiError, apiPost } from "@/lib/api";
import type { CopilotExecuteOut, CopilotPromptOut } from "@/lib/types";
import LiquidGlassButton from "./LiquidGlassButton";
import { SectionHeading } from "./SectionHeading";

const PRESET_PROMPTS = [
  "Which flags does guest-demo-1 see?",
  "Enable promo_banner in production",
  "Start guarded rollout for new_checkout v2",
];

export function FlagsmithCopilot() {
  const [prompt, setPrompt] = useState("");
  const [env, setEnv] = useState("production");
  const [approver, setApprover] = useState("srinjoy356@gmail.com");
  const [loading, setLoading] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [response, setResponse] = useState<CopilotPromptOut | null>(null);
  const [executed, setExecuted] = useState<CopilotExecuteOut | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  async function submitPrompt(overridePrompt?: string) {
    const activePrompt = (overridePrompt ?? prompt).trim();
    if (!activePrompt) return;
    if (overridePrompt) setPrompt(overridePrompt);
    setLoading(true);
    setErrorMsg(null);
    setExecuted(null);
    try {
      const res = await apiPost<CopilotPromptOut>("/agent/prompt", {
        prompt: activePrompt,
        env,
      });
      setResponse(res);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? `Copilot error ${err.status}: ${JSON.stringify(err.body)}`
          : "Failed to reach Flagsmith Copilot."
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleExecute() {
    if (!response || !response.requires_approval || !response.flag || response.action_type === "none") {
      return;
    }
    setExecuting(true);
    setErrorMsg(null);
    try {
      const res = await apiPost<CopilotExecuteOut>("/agent/execute", {
        approver,
        action_type: response.action_type,
        env: response.env || env,
        flag: response.flag,
        params: response.params,
      });
      setExecuted(res);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? `Execution blocked (${err.status}): ${JSON.stringify(err.body)}`
          : "Failed to execute approved action."
      );
    } finally {
      setExecuting(false);
    }
  }

  return (
    <section className="pixel-panel border-t-4 border-t-[#38bdf8] p-5 space-y-4">
      <SectionHeading
        title="Flagsmith Copilot (NL -> Plan -> Human Gate)"
        rightLabel="TRACK 02 · READ-ONLY UNLESS APPROVED"
      />

      <div className="flex flex-wrap gap-2">
        {PRESET_PROMPTS.map((preset) => (
          <button
            key={preset}
            type="button"
            onClick={() => submitPrompt(preset)}
            className="border border-[var(--hairline)] bg-[#050312]/50 px-2.5 py-1 font-mono text-xs text-[var(--muted)] hover:border-[#38bdf8] hover:text-[var(--ink)] transition-colors"
          >
            {preset}
          </button>
        ))}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submitPrompt();
        }}
        className="flex flex-col gap-3 sm:flex-row sm:items-center"
      >
        <input
          type="text"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Ask about Flagsmith flags or propose a toggle / guarded rollout..."
          className="editorial-input flex-1"
          aria-label="Flagsmith Copilot prompt"
        />
        <select
          value={env}
          onChange={(e) => setEnv(e.target.value)}
          className="editorial-input sm:w-36"
          aria-label="Flagsmith environment"
        >
          <option value="production">production</option>
          <option value="development">development</option>
        </select>
        <LiquidGlassButton type="submit" disabled={loading || !prompt.trim()} variant="accent" size="sm">
          {loading ? "Thinking..." : "Ask Copilot"}
        </LiquidGlassButton>
      </form>

      {errorMsg ? (
        <div className="border-l-2 border-rose-500 bg-rose-950/30 p-3 text-xs font-mono text-rose-200">
          {errorMsg}
        </div>
      ) : null}

      {response ? (
        <div className="border border-[var(--hairline)] bg-[#050312]/60 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="micro-label text-[#38bdf8]">
                {response.kind === "proposal" ? "PROPOSED CHANGE (GATED)" : "READ-ONLY EVALUATION"}
              </span>
              <span className="font-mono text-xs text-[var(--muted)]">model: {response.model}</span>
            </div>
            <span
              className={`border px-2 py-0.5 font-mono text-xs ${
                response.requires_approval
                  ? "border-amber-400/50 bg-amber-400/10 text-amber-300"
                  : "border-emerald-400/50 bg-emerald-400/10 text-emerald-300"
              }`}
            >
              {response.requires_approval ? "REQUIRES HUMAN APPROVAL" : "ZERO WRITES · SAFE READ"}
            </span>
          </div>

          <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-[var(--ink)]">
            {response.answer_markdown}
          </pre>

          {response.requires_approval && !executed ? (
            <div className="border-t border-[var(--hairline)] pt-3 space-y-3">
              <div className="font-mono text-xs text-[var(--muted)]">
                Proposed API action: <code className="text-[var(--ink)]">{response.action_type}</code>{" "}
                on <code className="text-[var(--ink)]">{response.env}/{response.flag}</code> · params{" "}
                <code className="text-[var(--ink)]">{JSON.stringify(response.params)}</code>
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <div className="flex-1 min-w-[220px]">
                  <label className="micro-label mb-1 block">Approver Email (Allow-List)</label>
                  <input
                    value={approver}
                    onChange={(e) => setApprover(e.target.value)}
                    className="editorial-input w-full"
                    aria-label="Copilot approver email"
                  />
                </div>
                <LiquidGlassButton
                  onClick={() => void handleExecute()}
                  disabled={executing}
                  variant="accent"
                  size="sm"
                >
                  {executing ? "Executing..." : "Approve & Execute in Flagsmith"}
                </LiquidGlassButton>
                <LiquidGlassButton
                  onClick={() => {
                    setResponse(null);
                    setExecuted(null);
                  }}
                  variant="dark"
                  size="sm"
                >
                  Discard
                </LiquidGlassButton>
              </div>
            </div>
          ) : null}

          {executed ? (
            <div className="border-l-2 border-emerald-400 bg-emerald-950/30 p-3 text-xs font-mono text-emerald-200">
              {executed.status}: {executed.detail} (approved by {executed.approver})
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
