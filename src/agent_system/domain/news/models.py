"""The news feed's typed data."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Topic(StrEnum):
    SCIENCE = "science"
    TECHNOLOGY = "technology"
    AI = "ai"
    GOOD_NEWS = "good_news"
    FUNNY = "funny"


class NewsSource(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str               # stored with every story, so keep it when a feed address changes
    name: str
    topic: Topic
    feed_url: str
    homepage: str


class Story(BaseModel):
    """One feed entry, reduced to plain text and web addresses."""

    source_id: str
    title: str
    url: str
    summary: str = ""
    image_url: str | None = None
    published_at: datetime          # naive UTC, like every other time in this database
