"""SQLAlchemy models for the News feature: stories, their pictures and each feed's last visit.

Imported from `persistence/__init__.py` so `Base.metadata.create_all` at startup creates the
tables; there is no migration tool in this project, so these are new tables.

Nothing here belongs to a user: the sources are a fixed list and the stories are public, so
every signed-in user reads the same rows.
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from agent_system.adapters.outbound.persistence.database import Base


class NewsStoryModel(Base):
    __tablename__ = "news_stories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(40), index=True)     # an id from domain/news/sources.py
    url_key: Mapped[str] = mapped_column(String(64), unique=True)      # domain/news/dedupe.py
    title_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)  # never sent to the browser
    published_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NewsImageModel(Base):
    """Our own copy of a story's picture, made the first time someone looks at it.
    A row without content records a failed attempt, so it is not repeated on every view."""

    __tablename__ = "news_images"

    story_id: Mapped[str] = mapped_column(String(36), ForeignKey("news_stories.id", ondelete="CASCADE"), primary_key=True)
    content: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NewsFeedModel(Base):
    """When a source was last read and how that went."""

    __tablename__ = "news_feeds"

    source_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime)
    ok: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)   # why it failed
