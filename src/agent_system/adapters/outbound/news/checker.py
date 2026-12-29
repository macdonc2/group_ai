"""Have the stored stories labelled, so that the filter can decide about them.

A story is hidden until it has a label. One that could not be labelled is recorded with the
reason and tried again after `RETRY_AFTER`; it is never shown unchecked.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from agent_system.adapters.outbound.llm.failures import note_failure
from agent_system.adapters.outbound.llm.news_agent import StoryText, about_the_text, label_stories
from agent_system.adapters.outbound.persistence.database import Database
from agent_system.adapters.outbound.persistence.news_models import NewsLabelModel, NewsStoryModel
from agent_system.adapters.outbound.persistence.news_repository import SQLAlchemyNewsRepository
from agent_system.adapters.outbound.persistence.trace_repository import save_turn_trace
from agent_system.adapters.outbound.telemetry import (
    TurnTrace,
    bind_trace,
    install_llm_capture,
    set_current_node,
)
from agent_system.domain.news.filter import is_shown, placed
from agent_system.domain.news.models import StoryLabel
from agent_system.domain.news.sources import SOURCE_BY_ID

logger = logging.getLogger(__name__)

RETRY_AFTER = timedelta(minutes=30)
BATCH = 20                # stories per model call
AT_ONCE = 4               # model calls at the same time
GIVE_UP_AFTER = 8         # unusable answers in a row before the model, not a story, is taken to be the trouble
MAX_SPLITS = 20           # per refresh: how often a failed batch is halved to find the story behind it

NO_LABEL = "The model gave no usable label for this story."
UNFIT_MODEL = "The model that checks stories keeps giving answers the app cannot use."

Labeller = Callable[[list[StoryText]], Awaitable[list[StoryLabel | None]]]


def concerns(failed: NewsLabelModel, user_id: str) -> bool:
    """False for a failure of somebody else's key, which says nothing about this person's."""
    return failed.failed_for in (None, user_id)


def due_for_label(rows: list[tuple[NewsStoryModel, NewsLabelModel | None]], now: datetime,
                  user_id: str) -> list[NewsStoryModel]:
    return [story for story, failed in rows
            if failed is None or not concerns(failed, user_id) or failed.tried_at <= now - RETRY_AFTER]


class StoryChecker:
    """Labels stories during one refresh, on behalf of the person whose visit started it."""

    def __init__(self, *, user_id: str, model: Any = None, label: Labeller | None = None) -> None:
        self._user_id = user_id
        self._label: Labeller = label or (lambda stories: label_stories(stories, model=model))
        self._turn = asyncio.Lock()                # one pass at a time, so no story is sent twice
        self._slots = asyncio.Semaphore(AT_ONCE)
        self._splits_left = MAX_SPLITS
        self._unusable = 0                         # answers in a row that did not fit
        self._problem: str | None = None           # why the model cannot be used; ends the checking for this refresh

    async def check(self, db: Database, storing: asyncio.Lock) -> None:
        """Label every stored story that is due. Never raises. `storing` is the collector's lock
        around its writes: SQLite takes one writer at a time."""
        async with self._turn:
            try:
                await self._pass(db, storing)
            except Exception as exc:  # noqa: BLE001 - background work; tried again at the next visit
                logger.warning("news: checking stories failed: %s", type(exc).__name__)

    async def _pass(self, db: Database, storing: asyncio.Lock) -> None:
        async with db.session() as session:
            rows = await SQLAlchemyNewsRepository(session).unlabelled(list(SOURCE_BY_ID))
        stories = due_for_label(rows, datetime.utcnow(), self._user_id)
        if not stories or self._problem:
            return
        install_llm_capture()
        trace = TurnTrace()
        trace.user_input = f"Label {len(stories)} news stories"
        done: list[StoryLabel] = []
        with bind_trace(trace, name="news"):
            token = set_current_node("News")
            try:
                trace.enter_node("News")
                await asyncio.gather(*(self._batch(db, storing, stories[at:at + BATCH], done)
                                       for at in range(0, len(stories), BATCH)))
            finally:
                token.var.reset(token)
                hidden = sum(not is_shown(label) for label in done)
                trace.finish(response=f"{len(done)} labelled, {hidden} of them hidden, {len(stories) - len(done)} failed",
                             error="error" if self._problem else None)
        logger.info("news: %s", trace.response)
        async with storing:
            await save_turn_trace(trace, user_id=self._user_id, conversation_id="news", source="news", database=db)

    async def _batch(self, db: Database, storing: asyncio.Lock, stories: list[NewsStoryModel],
                     done: list[StoryLabel]) -> None:
        async with self._slots:
            labels, problem = await self._ask(stories)
        if labels is None and problem is None and len(stories) > 1 and self._splits_left > 0:
            self._splits_left -= 1
            middle = len(stories) // 2
            await asyncio.gather(*(self._batch(db, storing, half, done) for half in (stories[:middle], stories[middle:])))
            return
        now = datetime.utcnow()
        async with storing, db.session() as session:
            repo = SQLAlchemyNewsRepository(session)
            for story, label in zip(stories, labels or [None] * len(stories), strict=True):
                if label is None:
                    await repo.put_failed_label(story.id, problem or NO_LABEL, now,
                                                failed_for=self._user_id if problem else None)
                else:
                    await repo.put_label(story.id, placed(label, SOURCE_BY_ID[story.source_id]), now)
                    done.append(label)
            await session.commit()

    async def _ask(self, stories: list[NewsStoryModel]) -> tuple[list[StoryLabel | None] | None, str | None]:
        """The labels, or None and why the model cannot be used. None without a reason means the
        failure may lie in one of the stories."""
        if self._problem:
            return None, self._problem
        try:
            labels = await self._label([_shown_to_model(story) for story in stories])
            self._unusable = 0
            return labels, None
        except Exception as exc:  # noqa: BLE001 - every failure leaves the stories hidden
            if about_the_text(exc):
                logger.warning("news: %d stories could not be labelled together: %s", len(stories), type(exc).__name__)
                self._unusable += 1
                if self._unusable >= GIVE_UP_AFTER:
                    self._problem = UNFIT_MODEL
                return None, self._problem
            logger.exception("news: the model could not be used")
            self._problem = note_failure(exc)
            return None, self._problem


def _shown_to_model(story: NewsStoryModel) -> StoryText:
    source = SOURCE_BY_ID[story.source_id]
    return StoryText(site=source.name, usual_topic=source.topic, title=story.title, text=story.summary)
