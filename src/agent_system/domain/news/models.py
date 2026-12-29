"""The news feed's typed data."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict


class Topic(StrEnum):
    SCIENCE = "science"
    TECHNOLOGY = "technology"
    AI = "ai"
    GOOD_NEWS = "good_news"
    FUNNY = "funny"
    HOUSTON = "houston"          # a place, not a subject: every story of a Houston source, and no other


class Politics(StrEnum):
    """How much of a story is politics. What each level means to the model is in `prompts/news.py`."""

    NONE = "none"
    PASSING = "passing"          # a government or a law is background to a story about something else
    CENTRAL = "central"          # the story is about politics, policy, regulation or public money


class Tone(StrEnum):
    UPLIFTING = "uplifting"
    FUNNY = "funny"
    NEUTRAL = "neutral"
    SERIOUS = "serious"          # bad or worrying news, told plainly
    RAGE_BAIT = "rage_bait"      # written to make the reader angry, scared or contemptuous


class Mark(StrEnum):
    """What a person did with a story."""

    SAVED = "saved"              # kept until they let go of it, however old it gets
    HIDDEN = "hidden"            # left out of their feed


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


class StoryLabel(BaseModel):
    """What the model says about one story. `filter.py` decides what follows from it."""

    model_config = ConfigDict(frozen=True)

    reason: Annotated[str, AfterValidator(lambda text: text[:300])]      # cut, not refused: it decides nothing
    topic: Topic
    politics: Politics
    tone: Tone
