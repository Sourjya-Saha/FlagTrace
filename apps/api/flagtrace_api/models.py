"""SQLAlchemy ORM models matching Section 12 of the FlagTrace blueprint."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from flagtrace_api.db import Base, JSONVariant


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class FlagEvent(Base):
    """Normalized flag change event from Flagsmith webhook or audit reconciliation."""

    __tablename__ = "flag_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    env: Mapped[str] = mapped_column(String(128), index=True)
    flag: Mapped[str] = mapped_column(String(256), index=True)
    actor: Mapped[str] = mapped_column(String(256), default="unknown")
    action: Mapped[str] = mapped_column(String(64), default="FLAG_UPDATED")
    source: Mapped[str] = mapped_column(String(64), default="webhook")
    dedupe_key: Mapped[str] = mapped_column(String(256), unique=True, index=True)
    project_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feature_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    environment_api_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    unknown_fields: Mapped[list[str]] = mapped_column(JSONVariant, default=list)
    raw_payload: Mapped[dict] = mapped_column(JSONVariant, default=dict)

    snapshots: Mapped[list["Snapshot"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    guardrail_runs: Mapped[list["GuardrailRun"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class ExternalEvent(Base):
    """Deploys and external context events posted by CI/CD or operators."""

    __tablename__ = "external_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(64), index=True)  # deploy, incident, etc.
    service: Mapped[str] = mapped_column(String(128), index=True)
    env: Mapped[str] = mapped_column(String(128), default="production", index=True)
    ref: Mapped[str] = mapped_column(String(256))
    actor: Mapped[str] = mapped_column(String(256), default="ci")
    details_json: Mapped[dict] = mapped_column(JSONVariant, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Snapshot(Base):
    """Configuration snapshot with provenance, completeness, and SHA-256 hash."""

    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int | None] = mapped_column(
        ForeignKey("flag_events.id", ondelete="CASCADE"), nullable=True, index=True
    )
    env: Mapped[str] = mapped_column(String(128), index=True)
    flag: Mapped[str] = mapped_column(String(256), index=True)
    phase: Mapped[str] = mapped_column(String(32))  # before | after | rolling | verify
    state_json: Mapped[dict] = mapped_column(JSONVariant, default=dict)
    state_hash: Mapped[str] = mapped_column(String(64), index=True)
    provenance: Mapped[str] = mapped_column(String(64))
    completeness: Mapped[str] = mapped_column(String(32))  # COMPLETE | PARTIAL
    age_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    chain_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    event: Mapped[FlagEvent | None] = relationship(back_populates="snapshots")

    __table_args__ = (Index("ix_snapshots_env_flag_created", "env", "flag", "created_at"),)


class Incident(Base):
    """Incident grouping overlapping breaches and recovery decisions in an environment."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    env: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(512))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", index=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    runs: Mapped[list["GuardrailRun"]] = relationship(back_populates="incident")
    suspects: Mapped[list["Suspect"]] = relationship(back_populates="incident", cascade="all, delete-orphan")
    triage: Mapped["IncidentTriage | None"] = relationship(
        back_populates="incident", uselist=False, cascade="all, delete-orphan"
    )
    fix_proposal: Mapped["IncidentFixProposal | None"] = relationship(
        back_populates="incident", uselist=False, cascade="all, delete-orphan"
    )


class GuardrailRun(Base):
    """Per-change guardrail state machine."""

    __tablename__ = "guardrail_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("flag_events.id", ondelete="CASCADE"), index=True)
    incident_id: Mapped[int | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    guardrail: Mapped[str] = mapped_column(String(128), index=True)
    env: Mapped[str] = mapped_column(String(128), index=True)
    flag: Mapped[str] = mapped_column(String(256), index=True)
    variant: Mapped[str] = mapped_column(String(128), default="v2")
    state: Mapped[str] = mapped_column(String(32), default="WATCHING", index=True)
    policy_version: Mapped[int] = mapped_column(Integer, default=1)
    looks: Mapped[int] = mapped_column(Integer, default=0)
    consecutive_breaches: Mapped[int] = mapped_column(Integer, default=0)
    notified: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verify_after_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    event: Mapped[FlagEvent] = relationship(back_populates="guardrail_runs")
    incident: Mapped[Incident | None] = relationship(back_populates="runs")
    assessments: Mapped[list["Assessment"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    approvals: Mapped[list["Approval"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    transitions: Mapped[list["StateTransition"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class StateTransition(Base):
    """Immutable audit log of every state machine transition."""

    __tablename__ = "state_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("guardrail_runs.id", ondelete="CASCADE"), index=True)
    from_state: Mapped[str] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(256))
    policy_version: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_json: Mapped[dict] = mapped_column(JSONVariant, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[GuardrailRun] = relationship(back_populates="transitions")


class Assessment(Base):
    """Per-look SLI telemetry and Bayesian evidence record."""

    __tablename__ = "assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("guardrail_runs.id", ondelete="CASCADE"), index=True)
    sli: Mapped[str] = mapped_column(String(128))
    variant: Mapped[str] = mapped_column(String(128))
    n: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    control_n: Mapped[int] = mapped_column(Integer, default=0)
    control_errors: Mapped[int] = mapped_column(Integer, default=0)
    control_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    p_worse: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict: Mapped[str] = mapped_column(String(32))  # OK | BREACH | INCONCLUSIVE | BLIND
    coverage: Mapped[float | None] = mapped_column(Float, nullable=True)
    window: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[GuardrailRun] = relationship(back_populates="assessments")


class Suspect(Base):
    """Ranked suspect candidate for an incident."""

    __tablename__ = "suspects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[int | None] = mapped_column(
        ForeignKey("flag_events.id", ondelete="SET NULL"), nullable=True
    )
    external_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("external_events.id", ondelete="SET NULL"), nullable=True
    )
    label: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(32), default="flag")  # flag | deploy
    score: Mapped[float] = mapped_column(Float)
    p_worse: Mapped[float | None] = mapped_column(Float, nullable=True)
    proximity: Mapped[float] = mapped_column(Float)
    exposure: Mapped[float] = mapped_column(Float)
    reading: Mapped[str] = mapped_column(String(128))
    reasons_json: Mapped[list[str]] = mapped_column(JSONVariant, default=list)
    alternatives_json: Mapped[list[dict]] = mapped_column(JSONVariant, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    incident: Mapped[Incident] = relationship(back_populates="suspects")


class Approval(Base):
    """Authorised (or denied) human decision on a guardrail run."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("guardrail_runs.id", ondelete="CASCADE"), index=True)
    decision: Mapped[str] = mapped_column(String(32))  # approve | dismiss | denied
    strategy: Mapped[str] = mapped_column(String(32), default="restore")
    approver: Mapped[str] = mapped_column(String(256))
    channel: Mapped[str] = mapped_column(String(64), default="dashboard")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    authorized: Mapped[bool] = mapped_column(Boolean, default=True)
    override_conflict: Mapped[bool] = mapped_column(Boolean, default=False)

    run: Mapped[GuardrailRun] = relationship(back_populates="approvals")
    recoveries: Mapped[list["Recovery"]] = relationship(
        back_populates="approval", cascade="all, delete-orphan"
    )


class Recovery(Base):
    """Idempotent recovery execution and post-restore verification."""

    __tablename__ = "recoveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    approval_id: Mapped[int | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL"), nullable=True, index=True
    )
    run_id: Mapped[int] = mapped_column(ForeignKey("guardrail_runs.id", ondelete="CASCADE"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(256), unique=True, index=True)
    from_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    to_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    strategy: Mapped[str] = mapped_column(String(32), default="restore")
    result: Mapped[str] = mapped_column(String(32))  # SUCCESS | CONFLICT | FAILED | RATE_LIMITED
    config_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    health_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    policy_version: Mapped[int] = mapped_column(Integer, default=1)
    details_json: Mapped[dict] = mapped_column(JSONVariant, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    approval: Mapped[Approval | None] = relationship(back_populates="recoveries")


class Rollout(Base):
    """Guarded Rollout Runner state."""

    __tablename__ = "rollouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    flag: Mapped[str] = mapped_column(String(256), index=True)
    env: Mapped[str] = mapped_column(String(128), index=True)
    variation: Mapped[str] = mapped_column(String(128))
    stages_json: Mapped[list[int]] = mapped_column(JSONVariant, default=list)
    hold_s: Mapped[int] = mapped_column(Integer, default=600)
    gate: Mapped[str] = mapped_column(String(128))
    on_breach: Mapped[str] = mapped_column(String(64), default="pause_and_ask")
    state: Mapped[str] = mapped_column(String(32), default="RUNNING", index=True)
    stage_idx: Mapped[int] = mapped_column(Integer, default=0)
    started_by: Mapped[str] = mapped_column(String(256), default="operator")
    policy_version: Mapped[int] = mapped_column(Integer, default=1)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_advance_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    stages: Mapped[list["RolloutStage"]] = relationship(
        back_populates="rollout", cascade="all, delete-orphan", order_by="RolloutStage.stage_idx"
    )


class RolloutStage(Base):
    """Individual stage history within a Guarded Rollout."""

    __tablename__ = "rollout_stages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rollout_id: Mapped[int] = mapped_column(ForeignKey("rollouts.id", ondelete="CASCADE"), index=True)
    stage_idx: Mapped[int] = mapped_column(Integer)
    percentage: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(32), default="PENDING")
    preflight_json: Mapped[dict] = mapped_column(JSONVariant, default=dict)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("guardrail_runs.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    rollout: Mapped[Rollout] = relationship(back_populates="stages")


class Quarantine(Base):
    """Unverifiable or malformed webhooks stored for inspection without processing."""

    __tablename__ = "quarantine"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reason: Mapped[str] = mapped_column(String(256))
    raw_headers: Mapped[dict] = mapped_column(JSONVariant, default=dict)
    raw_body: Mapped[str] = mapped_column(Text)


class IncidentTriage(Base):
    """AI-generated read-only incident triage brief (Track 02)."""

    __tablename__ = "incident_triage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), unique=True, index=True
    )
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("guardrail_runs.id", ondelete="SET NULL"), nullable=True
    )
    model: Mapped[str] = mapped_column(String(128), default="gpt-4o-mini")
    source_mode: Mapped[str] = mapped_column(String(64), default="openai+flagsmith-api")
    code_path: Mapped[str] = mapped_column(Text)
    fault_mechanism: Mapped[str] = mapped_column(Text)
    blast_radius: Mapped[str] = mapped_column(Text)
    conflict_status: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(Text)
    evidence_refs_json: Mapped[list[str]] = mapped_column(JSONVariant, default=list)
    red_herrings_json: Mapped[list[dict]] = mapped_column(JSONVariant, default=list)
    slack_notified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    incident: Mapped[Incident] = relationship(back_populates="triage")


class IncidentFixProposal(Base):
    """Sandbox-verified AI code fix proposal gated by human approval (Track 02)."""

    __tablename__ = "incident_fix_proposals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), unique=True, index=True
    )
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("guardrail_runs.id", ondelete="SET NULL"), nullable=True
    )
    model: Mapped[str] = mapped_column(String(128), default="deterministic-fallback")
    target_file: Mapped[str] = mapped_column(String(512))
    patch_diff: Mapped[str] = mapped_column(Text)
    repro_output: Mapped[str] = mapped_column(Text)
    verify_output: Mapped[str] = mapped_column(Text)
    verify_passed: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="PROPOSED")
    applied_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    incident: Mapped[Incident] = relationship(back_populates="fix_proposal")
