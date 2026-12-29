"""Bring the stored stories up to date.

There is no scheduler in this app, so the news route starts a refresh when someone opens the
feed and a source is due. Each source has its own clock (`news_feeds`): read again after the
refresh interval, or after `RETRY_AFTER` when the last visit failed. One dead feed therefore
costs one request every half hour and never holds up the others.

Each source's new stories are handed to the checker (`checker.py`) as soon as they are stored.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from agent_system.adapters.outbound.news.checker import StoryChecker
from agent_system.adapters.outbound.news.feeds import MAX_AGE_DAYS, FeedError, fetch_feed
from agent_system.adapters.outbound.persistence.database import Database
from agent_system.adapters.outbound.persistence.news_models import NewsFeedModel
from agent_system.adapters.outbound.persistence.news_repository import SQLAlchemyNewsRepository
from agent_system.domain.news.models import NewsSource, Story
from agent_system.domain.news.sources import SOURCE_BY_ID, SOURCES

logger = logging.getLogger(__name__)

RETRY_AFTER = timedelta(minutes=30)
FEED_BUDGET_S = 20.0

_running: asyncio.Task[None] | None = None


def due_sources(states: dict[str, NewsFeedModel], now: datetime, hours: float) -> list[NewsSource]:
    """The sources to read now. An interval of 0 turns reading off."""
    if hours <= 0:
        return []
    wait = {True: timedelta(hours=hours), False: min(RETRY_AFTER, timedelta(hours=hours))}
    return [source for source in SOURCES
            if (state := states.get(source.id)) is None or state.checked_at <= now - wait[state.ok]]


def start_refresh(db: Database, due: list[NewsSource], checker: StoryChecker | None) -> asyncio.Task[None]:
    """Refresh in the background: read the due sources, and have unlabelled stories checked if
    there is a `checker`. While a refresh is running, later callers get that one."""
    global _running
    if _running is None or _running.done():
        _running = asyncio.get_running_loop().create_task(_refresh(db, due, checker))
    return _running


async def _read(source: NewsSource, now: datetime) -> list[Story] | FeedError:
    try:
        async with asyncio.timeout(FEED_BUDGET_S):
            return await fetch_feed(source, now)
    except FeedError as exc:
        return exc
    except TimeoutError:
        return FeedError("The site took too long to answer.")
    except Exception as exc:  # noqa: BLE001 - one odd feed must not stop the others
        logger.exception("news: reading %s failed", source.id)
        return FeedError(f"The feed could not be read ({type(exc).__name__}).")


async def _refresh(db: Database, due: list[NewsSource], checker: StoryChecker | None) -> None:
    """Read the due feeds together and store each one as soon as it has answered. Never raises."""
    now = datetime.utcnow()
    try:
        async with db.session() as session:
            await SQLAlchemyNewsRepository(session).prune(now - timedelta(days=MAX_AGE_DAYS), list(SOURCE_BY_ID))
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - background work; tried again at the next refresh
        logger.warning("news: removing old stories failed: %s", type(exc).__name__)
    one_at_a_time = asyncio.Lock()          # so two sources with the same story see each other's copy
    left_over = [checker.check(db, one_at_a_time)] if checker else []
    await asyncio.gather(*left_over, *(_collect(db, source, now, one_at_a_time, checker) for source in due))


async def _collect(db: Database, source: NewsSource, now: datetime, storing: asyncio.Lock,
                   checker: StoryChecker | None) -> None:
    result = await _read(source, now)
    failure = str(result) if isinstance(result, FeedError) else None
    if failure:
        logger.warning("news: %s gave no stories: %s", source.id, failure)
    try:
        # Its own transaction per source: if two servers collect at once, the loser of the
        # race on a story's unique key gives up on that source only, and the stories are there.
        async with storing, db.session() as session:
            repo = SQLAlchemyNewsRepository(session)
            if not isinstance(result, FeedError):
                await repo.add_new(result, now)
            await repo.record_visit(source.id, now, note=failure)
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - background work; tried again at the next refresh
        logger.warning("news: storing %s failed: %s", source.id, type(exc).__name__)
    if checker is not None:
        await checker.check(db, storing)
