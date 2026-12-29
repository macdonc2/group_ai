"""News API: stories from a fixed list of feeds, newest first, without politics and rage bait.

Every route needs a signed-in user; the stories themselves are the same for everyone, and what
a person saved or hid is theirs alone. No
request can name an address to fetch: the feeds are listed in `domain/news/sources.py`, and a
picture is asked for by its story's id.

Pictures are served from here as our own checked copy, to requests that carry the
Authorization header, so the frontend's image policy (`img-src 'self' data: blob:`) is unchanged.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from agent_system.adapters.inbound.api.dependencies import (
    CurrentUserId,
    SessionDep,
    SettingsDep,
    get_database,
    user_api_key,
)
from agent_system.adapters.outbound.news.checker import StoryChecker, concerns, due_for_label
from agent_system.adapters.outbound.news.collector import due_sources, start_refresh
from agent_system.adapters.outbound.persistence import SQLAlchemyUserRepository
from agent_system.adapters.outbound.persistence.news_models import (
    NewsImageModel,
    NewsLabelModel,
    NewsStoryModel,
)
from agent_system.adapters.outbound.persistence.news_repository import SQLAlchemyNewsRepository
from agent_system.adapters.outbound.web.page_images import FetchedImage
from agent_system.composition_root.config import Settings
from agent_system.domain.news.models import Mark, Topic
from agent_system.domain.news.sources import SOURCE_BY_ID, SOURCES
from agent_system.domain.value_objects import UserId

router = APIRouter(prefix="/news", tags=["news"])
logger = logging.getLogger(__name__)

_FIRST_WAIT_S = 5.0                        # how long the very first visitor waits for stories
NO_KEY = "Stories are checked by a model before they are shown, and there is no OpenAI API key. " \
         "Add one in the account menu, under API Key Settings."
_IMAGE_RETRY = timedelta(hours=6)          # before a picture that could not be copied is tried again
_image_slots = asyncio.Semaphore(4)


class StoryRead(BaseModel):
    id: str
    title: str
    summary: str
    url: str                      # the article, on its own site
    source_id: str
    source: str
    topic: Topic                  # the story's own, as labelled; it can differ from its source's
    published_at: datetime
    has_image: bool               # GET /news/{id}/image is worth asking for


class NewsPage(BaseModel):
    stories: list[StoryRead]
    refreshing: bool              # newer stories are being collected or checked; ask again in a few seconds
    unchecked: int                # stories held back because no model has labelled them yet, whatever their topic
    check_problem: str | None     # why that is, when it will not sort itself out in a moment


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


def _read(row: NewsStoryModel, topic: Topic) -> StoryRead:
    source = SOURCE_BY_ID.get(row.source_id)              # None: a saved story whose source was dropped
    name = source.name if source else urlsplit(row.url).hostname or row.source_id
    return StoryRead(id=row.id, title=row.title, summary=row.summary, url=row.url, source_id=row.source_id,
                     source=name, topic=topic, published_at=_utc(row.published_at),
                     has_image=row.image_url is not None)


@router.get("")
async def list_news(
    current_user_id: CurrentUserId,
    settings: SettingsDep,
    topic: Topic | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=100_000),
) -> NewsPage:
    """Stored stories that passed the check, newest first. Sources that are due are read in the
    background and new stories are labelled there; only a request that would otherwise come back
    empty waits for that, and not for long."""
    db = get_database()
    sources = [source.id for source in SOURCES]

    async def stored() -> tuple[list[tuple[NewsStoryModel, Topic]], list[tuple[NewsStoryModel, NewsLabelModel | None]]]:
        async with db.session() as session:
            repo = SQLAlchemyNewsRepository(session)
            shown = await repo.latest(sources, topic=topic, limit=limit, offset=offset, user_id=current_user_id)
            return shown, await repo.unlabelled(sources)

    async with db.session() as session:
        states = await SQLAlchemyNewsRepository(session).feed_states()
        api_key = user_api_key(await SQLAlchemyUserRepository(session).get(UserId.from_string(current_user_id)), settings)
    rows, unchecked = await stored()
    now = datetime.utcnow()
    due = due_sources(states, now, settings.news_refresh_hours)
    refresh = None
    if due or (api_key and due_for_label(unchecked, now, current_user_id)):
        checker = make_checker(current_user_id, api_key, settings) if api_key else None
        refresh = start_refresh(db, due, checker)
        if not rows and offset == 0:
            await asyncio.wait([refresh], timeout=_FIRST_WAIT_S)
            rows, unchecked = await stored()
    failed = max((label for _, label in unchecked if label is not None and concerns(label, current_user_id)),
                 key=lambda label: label.tried_at, default=None)
    problem = (failed.note if failed else None) if api_key else NO_KEY
    return NewsPage(stories=[_read(row, label) for row, label in rows],
                    refreshing=refresh is not None and not refresh.done(),
                    unchecked=len(unchecked), check_problem=problem if unchecked else None)


def make_checker(user_id: str, api_key: str, settings: Settings) -> StoryChecker:
    """The model that labels new stories, on this person's key (a seam for tests)."""
    from agent_system.adapters.outbound.llm.agents import _get_model

    return StoryChecker(user_id=user_id, model=_get_model(settings.news_label_model or settings.fallback_model, api_key))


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


@router.get("/saved")
async def list_saved(current_user_id: CurrentUserId, session: SessionDep) -> list[StoryRead]:
    """What the caller saved, latest first, however old the stories are."""
    return [_read(row, topic) for row, topic in await SQLAlchemyNewsRepository(session).saved(current_user_id)]


@router.put("/{story_id}/{mark}", status_code=status.HTTP_204_NO_CONTENT)
async def mark_story(story_id: str, mark: Mark, current_user_id: CurrentUserId, session: SessionDep) -> None:
    """Save or hide a story, for the caller only. A story the filter holds back is not found here
    either, so saving cannot be used to see it."""
    repo = SQLAlchemyNewsRepository(session)
    found = await repo.is_shown(story_id, list(SOURCE_BY_ID))
    if found:
        try:
            await repo.put_mark(current_user_id, story_id, mark, datetime.utcnow())
            await session.commit()
        except IntegrityError:                           # marked by a second click, or the story just expired
            await session.rollback()
            found = await repo.get(story_id) is not None
    if not found:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This story is no longer in the feed.")


@router.delete("/{story_id}/{mark}", status_code=status.HTTP_204_NO_CONTENT)
async def unmark_story(story_id: str, mark: Mark, current_user_id: CurrentUserId, session: SessionDep) -> None:
    await SQLAlchemyNewsRepository(session).drop_mark(current_user_id, story_id, mark)
    await session.commit()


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
