"""News API: stories from a fixed list of feeds, newest first.

Every route needs a signed-in user; the stories themselves are the same for everyone. No
request can name an address to fetch: the feeds are listed in `domain/news/sources.py`, and a
picture is asked for by its story's id.

Pictures are served from here as our own checked copy, to requests that carry the
Authorization header, so the frontend's image policy (`img-src 'self' data: blob:`) is unchanged.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from agent_system.adapters.inbound.api.dependencies import (
    CurrentUserId,
    SessionDep,
    SettingsDep,
    get_database,
)
from agent_system.adapters.outbound.news.collector import due_sources, start_refresh
from agent_system.adapters.outbound.persistence.news_models import NewsImageModel, NewsStoryModel
from agent_system.adapters.outbound.persistence.news_repository import SQLAlchemyNewsRepository
from agent_system.adapters.outbound.web.page_images import FetchedImage
from agent_system.domain.news.models import Topic
from agent_system.domain.news.sources import SOURCE_BY_ID, SOURCES

router = APIRouter(prefix="/news", tags=["news"])
logger = logging.getLogger(__name__)

_FIRST_WAIT_S = 5.0                        # how long the very first visitor waits for stories
_IMAGE_RETRY = timedelta(hours=6)          # before a picture that could not be copied is tried again
_image_slots = asyncio.Semaphore(4)


class StoryRead(BaseModel):
    id: str
    title: str
    summary: str
    url: str                      # the article, on its own site
    source_id: str
    source: str
    topic: Topic
    published_at: datetime
    has_image: bool               # GET /news/{id}/image is worth asking for


class NewsPage(BaseModel):
    stories: list[StoryRead]
    refreshing: bool              # newer stories are being collected; ask again in a few seconds


class SourceRead(BaseModel):
    id: str
    name: str
    topic: Topic
    homepage: str
    checked_at: datetime | None   # None: never read yet
    ok: bool | None
    note: str | None              # why the last visit failed


def _utc(when: datetime) -> datetime:
    """Stored times are naive UTC; say so on the wire, or a browser reads them as local time."""
    return when.replace(tzinfo=UTC)


def _read(row: NewsStoryModel) -> StoryRead:
    source = SOURCE_BY_ID[row.source_id]
    return StoryRead(id=row.id, title=row.title, summary=row.summary, url=row.url, source_id=source.id,
                     source=source.name, topic=source.topic, published_at=_utc(row.published_at),
                     has_image=row.image_url is not None)


@router.get("")
async def list_news(
    current_user_id: CurrentUserId,
    settings: SettingsDep,
    topic: Topic | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100_000),
) -> NewsPage:
    """Stored stories, newest first. Sources that are due are read in the background; only a
    request that would otherwise come back empty waits for them, and not for long."""
    db = get_database()
    sources = [source.id for source in SOURCES if topic is None or source.topic is topic]

    async def stored() -> list[NewsStoryModel]:
        async with db.session() as session:
            return await SQLAlchemyNewsRepository(session).latest(sources, limit=limit, offset=offset)

    async with db.session() as session:
        states = await SQLAlchemyNewsRepository(session).feed_states()
    rows = await stored()
    due = due_sources(states, datetime.utcnow(), settings.news_refresh_hours)
    refresh = start_refresh(db, due) if due else None
    if refresh is not None and not rows and offset == 0:
        await asyncio.wait([refresh], timeout=_FIRST_WAIT_S)
        rows = await stored()
    return NewsPage(stories=[_read(row) for row in rows], refreshing=refresh is not None and not refresh.done())


@router.get("/sources")
async def list_sources(current_user_id: CurrentUserId, session: SessionDep) -> list[SourceRead]:
    """The feeds the news comes from, with how the last visit to each one went."""
    states = await SQLAlchemyNewsRepository(session).feed_states()
    return [
        SourceRead(id=source.id, name=source.name, topic=source.topic, homepage=source.homepage,
                   checked_at=_utc(state.checked_at) if state else None, ok=state.ok if state else None,
                   note=state.note if state else None)
        for source in SOURCES for state in [states.get(source.id)]
    ]


async def copy_image(url: str) -> FetchedImage | None:
    """A checked, re-encoded copy of a picture (a seam for tests)."""
    from agent_system.adapters.outbound.web.page_images import fetch_image

    return await fetch_image(url)


def _settled(image: NewsImageModel | None) -> bool:
    """True when there is nothing to fetch: we have the picture, or it failed a short while ago."""
    return image is not None and (image.content is not None or image.fetched_at > datetime.utcnow() - _IMAGE_RETRY)


@router.get("/{story_id}/image")
async def story_image(story_id: str, current_user_id: CurrentUserId) -> Response:
    """A story's picture, copied from its site the first time anyone asks."""
    db = get_database()

    async def stored() -> tuple[NewsStoryModel | None, NewsImageModel | None]:
        async with db.session() as session:
            repo = SQLAlchemyNewsRepository(session)
            return await repo.get(story_id), await repo.get_image(story_id)

    story, image = await stored()
    if story is not None and story.image_url and not _settled(image):
        async with _image_slots:
            _, image = await stored()                    # someone may have copied it while we queued
            if not _settled(image):
                copy = await copy_image(story.image_url)
                image = NewsImageModel(content=copy.data if copy else None,
                                       content_type=copy.mime if copy else None)
                try:
                    async with db.session() as session:
                        await SQLAlchemyNewsRepository(session).put_image(story_id, image.content, image.content_type)
                        await session.commit()
                except IntegrityError:                   # stored by another request, or the story just expired
                    logger.info("news: picture for %s was not stored", story_id)
    if image is None or image.content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No picture")
    return Response(content=image.content, media_type=image.content_type,
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})
