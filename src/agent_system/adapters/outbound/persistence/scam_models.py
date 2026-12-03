"""SQLAlchemy models for the Scam Calls mode: calls, the items found in them, lookups, and the
people-search log.

Imported from `persistence/__init__.py` so `Base.metadata.create_all` creates the tables at
startup (no migration tool in this project; these are new tables).

Every row belongs to one user and every query filters by that user. Voicemail audio is not
stored, only its transcript.

`scam_people_search_log` is append-only and outlives the call it was about: deleting a call
removes its items and lookups but not the record that a reverse-phone lookup was run. It is
also how the daily cap is counted.

The shared scam list is the one thing in this mode that crosses accounts. `scam_shared` holds
one row per (kind, value) with a review status; `scam_shares` records which account shared it
from which of their items, one share per account per value, so the count shown is a count of
accounts, not of clicks. A value an admin hid stays hidden when it is shared again.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.sqlite import JSON
from sqlalchemy.orm import Mapped, mapped_column

from agent_system.adapters.outbound.persistence.database import Base


class ScamCallModel(Base):
    __tablename__ = "scam_calls"
    __table_args__ = (Index("ix_scam_calls_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    entered_by: Mapped[str] = mapped_column(String(20))                # form | paste | voicemail
    called_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)   # local time, as entered
    claimed_to_be: Mapped[str | None] = mapped_column(String(200), nullable=True)
    asked_for: Mapped[str | None] = mapped_column(String(300), nullable=True)
    call_type: Mapped[str] = mapped_column(String(20), default="unknown")         # live | recorded | unknown
    money_lost: Mapped[str | None] = mapped_column(String(100), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")                # notes, pasted text or the transcript
    suggestions: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)       # model's suggestions + dropped items
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScamItemModel(Base):
    __tablename__ = "scam_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    call_id: Mapped[str] = mapped_column(String(36), ForeignKey("scam_calls.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))       # phone | company | person | website | email | payment
    role: Mapped[str] = mapped_column(String(20))       # caller_id | callback | mentioned
    value: Mapped[str] = mapped_column(String(300))     # normalised (E.164, host, …)
    origin: Mapped[str] = mapped_column(String(20))     # form | pattern | model
    quote: Mapped[str | None] = mapped_column(String(400), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScamLookupModel(Base):
    __tablename__ = "scam_lookups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("scam_items.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    people: Mapped[bool] = mapped_column(Boolean, default=False)       # a reverse-phone (people) lookup
    status: Mapped[str] = mapped_column(String(20))                    # ok | nothing | error | not_configured
    lines: Mapped[list[str]] = mapped_column(JSON, default=list)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    links: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    in_report: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScamPeopleSearchLogModel(Base):
    __tablename__ = "scam_people_search_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    call_id: Mapped[str] = mapped_column(String(36))                   # no foreign key: the log outlives the call
    number: Mapped[str] = mapped_column(String(20))
    role: Mapped[str] = mapped_column(String(20))
    provider: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ScamSharedModel(Base):
    __tablename__ = "scam_shared"
    __table_args__ = (UniqueConstraint("kind", "value", name="uq_scam_shared_value"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))       # phone | website | email
    value: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="pending")   # pending | approved | hidden
    reviewed_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class ScamShareModel(Base):
    __tablename__ = "scam_shares"
    __table_args__ = (UniqueConstraint("shared_id", "user_id", name="uq_scam_share_account"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    shared_id: Mapped[str] = mapped_column(String(36), ForeignKey("scam_shared.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("scam_items.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
