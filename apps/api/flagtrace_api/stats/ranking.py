"""Explainable 0-100 heuristic suspect ranking (Section 7.5)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class SuspectCandidate:
    label: str
    kind: str  # "flag" | "deploy"
    evidence: float  # [0, 1] e.g., P(worse) or normalized before/after score
    minutes_ago: float
    exposure: float  # [0, 1]
    event_id: int | None = None
    external_event_id: int | None = None
    reasons: list[str] = field(default_factory=list)


@dataclass
class RankedSuspect:
    label: str
    kind: str
    score: float
    p_worse: float
    proximity: float
    exposure: float
    reading: str
    event_id: int | None
    external_event_id: int | None
    reasons: list[str]


def compute_proximity(minutes_ago: float) -> float:
    """Section 7.5: exp(-minutes since change / 10)."""
    return math.exp(-max(0.0, minutes_ago) / 10.0)


def compute_suspect_score(evidence: float, proximity: float, exposure: float) -> float:
    """Section 7.5: 100 x (0.5 x evidence + 0.3 x proximity + 0.2 x exposure)."""
    ev = max(0.0, min(1.0, evidence))
    pr = max(0.0, min(1.0, proximity))
    ex = max(0.0, min(1.0, exposure))
    return round(100.0 * (0.5 * ev + 0.3 * pr + 0.2 * ex), 1)


def _reading_for(kind: str, evidence: float) -> str:
    if evidence >= 0.90:
        return "Likely contributor"
    if evidence >= 0.35:
        return "Considered, weak evidence" if kind == "deploy" else "Weak evidence"
    return "No supporting evidence"


def rank_suspects(candidates: list[SuspectCandidate]) -> tuple[list[RankedSuspect], bool]:
    """Rank all recent flag changes and deploys; indicate if any suspect is supported."""
    ranked: list[RankedSuspect] = []
    for c in candidates:
        prox = compute_proximity(c.minutes_ago)
        score = compute_suspect_score(c.evidence, prox, c.exposure)
        reading = _reading_for(c.kind, c.evidence)
        reasons = list(c.reasons)
        reasons.append(
            f"Heuristic score {score}/100 (0.5*evidence({c.evidence:.3f}) + "
            f"0.3*proximity({prox:.2f}) + 0.2*exposure({c.exposure:.2f})); causality not established"
        )
        ranked.append(
            RankedSuspect(
                label=c.label,
                kind=c.kind,
                score=score,
                p_worse=round(c.evidence, 4),
                proximity=round(prox, 4),
                exposure=round(c.exposure, 4),
                reading=reading,
                event_id=c.event_id,
                external_event_id=c.external_event_id,
                reasons=reasons,
            )
        )

    ranked.sort(key=lambda r: (r.p_worse >= 0.90, r.score), reverse=True)
    has_supported = any(r.p_worse >= 0.85 for r in ranked)
    if not has_supported:
        for r in ranked:
            if r.reading != "No supporting evidence":
                r.reading = "Weak evidence (no sufficiently supported suspect)"
    return ranked, has_supported
