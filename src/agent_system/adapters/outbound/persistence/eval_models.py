"""SQLAlchemy models for turn traces and eval runs.

Imported from `persistence/__init__.py` so `Base.metadata.create_all` at
startup creates the tables; there is no migration tool in this project, so
these are new tables rather than new columns on existing ones.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column

from agent_system.adapters.outbound.persistence.database import Base


class TurnTraceModel(Base):
    """One traced agent turn from real traffic (chat or group chat)."""

    __tablename__ = "turn_traces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    conversation_id: Mapped[str] = mapped_column(String(36), index=True)
    message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="chat")  # chat | group
    user_input: Mapped[str] = mapped_column(Text, default="")
    path: Mapped[list[str]] = mapped_column(JSON, default=list)
    trace: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    total_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class TurnCheckModel(Base):
    """What the code checks found on one stored turn (`evals/turn_checks.py`), written when the
    trace is saved. One row per trace, flagged or not, so a missing row means "not checked" and
    the counts can be used as denominators."""

    __tablename__ = "turn_checks"

    trace_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    # {"tool_calls", "tool_failures", "searches", "searches_empty"}
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class EvalRunModel(Base):
    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    suite: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | complete | failed
    judge: Mapped[str] = mapped_column(String(16), default="openai")  # openai | jev | both | none
    git_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # {"pass_rate", "cases", "passed", "deterministic": {...}, "judge": {judge: {dim: mean}},
    #  "agreement": {...}, "latency": {...}, "cost": {...}, "failure_counts": {...}}
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    failure_analysis_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EvalCaseResultModel(Base):
    __tablename__ = "eval_case_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eval_runs.id", ondelete="CASCADE"), index=True
    )
    case_id: Mapped[str] = mapped_column(String(128), index=True)
    repeat: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    failure_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    case: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # the dataset case, for display
    scores: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # deterministic scorer output
    judgements: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # {judge: {rubric: {dims, rationale}}}
    turns: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # [{user, response, trace}]
    total_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    judge_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class EvalHumanLabelModel(Base):
    """A person's pass/fail on one case result, used to check the graders (see evals/calibration.py).

    `rubric` is a rubric name, or "overall" for the case as a whole. One label per result and rubric.
    """

    __tablename__ = "eval_human_labels"
    __table_args__ = (UniqueConstraint("result_id", "rubric", name="uq_eval_human_label"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    result_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("eval_case_results.id", ondelete="CASCADE"), index=True
    )
    rubric: Mapped[str] = mapped_column(String(64))
    passed: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[str] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TraceReviewModel(Base):
    """A person's reading of one real turn: verdict, free-text note and named failure modes
    (see evals/trace_review.py). One review per trace and reader."""

    __tablename__ = "trace_reviews"
    __table_args__ = (UniqueConstraint("trace_id", "user_id", name="uq_trace_review"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    trace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("turn_traces.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # None = noted, not yet judged
    note: Mapped[str] = mapped_column(Text, default="")
    failure_modes: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ConversationReviewModel(Base):
    """A person's reading of one whole conversation of theirs (a chat, a group chat, a day of
    journal messages): verdict, note, failure modes and the first turn that went wrong.
    One review per conversation and reader. Stand-alone turns use `trace_reviews`."""

    __tablename__ = "conversation_reviews"
    __table_args__ = (UniqueConstraint("user_id", "source", "conversation_id", name="uq_conversation_review"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    source: Mapped[str] = mapped_column(String(16))
    conversation_id: Mapped[str] = mapped_column(String(64), index=True)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # None = noted, not yet judged
    note: Mapped[str] = mapped_column(Text, default="")
    failure_modes: Mapped[list[str]] = mapped_column(JSON, default=list)
    first_bad_trace_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ReviewMarkModel(Base):
    """What a reviewer recorded about a unit beyond its verdict and failure modes: tags
    (`needed_correction`, `not_the_model`) and an explicit pass or fail on each criterion that
    has a written rubric. A new table, because `create_all` adds tables and not columns.
    `unit_id` is `Unit.id` from evals/trace_review.py. One row per unit and reader."""

    __tablename__ = "review_marks"
    __table_args__ = (UniqueConstraint("user_id", "unit_id", name="uq_review_mark"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    unit_id: Mapped[str] = mapped_column(String(120))
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    criteria: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)  # criterion -> "pass" | "fail"
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ReviewDiagnosisModel(Base):
    """The drill-down on a failed multi-turn conversation: whether the first bad turn could be
    told (the turn itself is `conversation_reviews.first_bad_trace_id`), what kind of failure
    it was, and whether that was decided by reading or by a replay."""

    __tablename__ = "review_diagnoses"
    __table_args__ = (UniqueConstraint("user_id", "unit_id", name="uq_review_diagnosis"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    unit_id: Mapped[str] = mapped_column(String(120))
    cannot_tell: Mapped[bool] = mapped_column(Boolean, default=False)
    kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(16), default="reading")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class FailureModeModel(Base):
    """What a failure mode means to the person who named it: a one-line definition and a few
    reviewed units pinned as reference examples. The name is the same normalised string the
    reviews carry in `failure_modes`; a mode used in reviews but never defined has no row here."""

    __tablename__ = "failure_modes"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_failure_mode"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(60))
    definition: Mapped[str] = mapped_column(Text, default="")
    examples: Mapped[list[str]] = mapped_column(JSON, default=list)  # unit ids
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ReviewNoteEmbeddingModel(Base):
    """The embedding of one review note, kept so grouping notes again costs nothing. Keyed by
    the note's text (`note_hash`), so an edited note is embedded again and the old row replaced."""

    __tablename__ = "review_note_embeddings"
    __table_args__ = (UniqueConstraint("user_id", "unit_id", name="uq_review_note_embedding"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    unit_id: Mapped[str] = mapped_column(String(120))
    note_hash: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32, native byte order
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
