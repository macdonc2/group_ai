"""SQLAlchemy models for the News feature: stories, their labels and pictures, each feed's last visit,
and what each person saved or hid.

Imported from `persistence/__init__.py` so `Base.metadata.create_all` at startup creates the
tables; there is no migration tool in this project, so these are new tables.

Only `news_marks` belongs to a user. The sources are a fixed list and the stories are public, so
every signed-in user reads the same rows of the other tables.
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


class NewsLabelModel(Base):
    """What the model said about a story (`domain/news/models.py: StoryLabel`). Its own table, as a new
    column on `news_stories` would not reach a database that already has that table.
    A row without a topic records a failed attempt: the story stays hidden and is tried again later."""

    __tablename__ = "news_labels"

    story_id: Mapped[str] = mapped_column(String(36), ForeignKey("news_stories.id", ondelete="CASCADE"), primary_key=True)
    topic: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    politics: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    note: Mapped[str] = mapped_column(String(300))              # the model's reason, or why the attempt failed
    tried_at: Mapped[datetime] = mapped_column(DateTime)
    # Whose model access failed (no credits, a rejected key); None when the story itself was the trouble.
    failed_for: Mapped[str | None] = mapped_column(String(36), nullable=True)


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


class NewsMarkModel(Base):
    """A story one person saved or hid. A row per mark, so saving and hiding never overwrite each other."""

    __tablename__ = "news_marks"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    story_id: Mapped[str] = mapped_column(String(36), ForeignKey("news_stories.id", ondelete="CASCADE"),
                                          primary_key=True, index=True)
    mark: Mapped[str] = mapped_column(String(10), primary_key=True)          # domain/news/models.py: Mark
    marked_at: Mapped[datetime] = mapped_column(DateTime)
