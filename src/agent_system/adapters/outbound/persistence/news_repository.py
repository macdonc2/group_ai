"""SQLAlchemy repository for the News feature. Stories are shared, so no method takes a user."""

from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_system.adapters.outbound.persistence.news_models import (
    NewsFeedModel,
    NewsImageModel,
    NewsLabelModel,
    NewsStoryModel,
)
from agent_system.domain.news.dedupe import title_key, url_key
from agent_system.domain.news.filter import SHOWN_POLITICS, SHOWN_TONES
from agent_system.domain.news.models import Story, StoryLabel, Topic

SAME_TITLE_DAYS = 14      # a matching headline from another source counts as the same story within this long


class SQLAlchemyNewsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ---- stories ----------------------------------------------------------

    async def add_new(self, stories: list[Story], now: datetime) -> int:
        """Store the stories not seen before (see `domain/news/dedupe.py`). The first copy wins
        and is not changed afterwards. Returns how many were new."""
        keys = {url_key(story.url) for story in stories}
        titles = {key for story in stories if (key := title_key(story.title))}
        known = set((await self._session.execute(
            select(NewsStoryModel.url_key).where(NewsStoryModel.url_key.in_(keys)))).scalars())
        told_by: dict[str, set[str]] = {}
        rows = await self._session.execute(
            select(NewsStoryModel.title_key, NewsStoryModel.source_id).where(
                NewsStoryModel.title_key.in_(titles),
                NewsStoryModel.published_at >= now - timedelta(days=SAME_TITLE_DAYS)))
        for key, source_id in rows:
            told_by.setdefault(key, set()).add(source_id)
        added = 0
        for story in stories:
            page, headline = url_key(story.url), title_key(story.title)
            if page in known or (headline and told_by.get(headline, set()) - {story.source_id}):
                continue
            known.add(page)
            self._session.add(NewsStoryModel(
                id=str(uuid4()), source_id=story.source_id, url_key=page, title_key=headline, title=story.title,
                url=story.url, summary=story.summary, image_url=story.image_url, published_at=story.published_at,
                created_at=now))
            added += 1
        await self._session.flush()
        return added

    async def latest(self, source_ids: list[str], *, limit: int, offset: int = 0,
                     topic: Topic | None = None) -> list[tuple[NewsStoryModel, Topic]]:
        """The stories to show, newest first, with the topic each was labelled with. This is where
        `domain/news/filter.py` is applied: a story with no label, or a dropped one, is not returned."""
        stmt = (
            select(NewsStoryModel, NewsLabelModel.topic)
            .join(NewsLabelModel, NewsLabelModel.story_id == NewsStoryModel.id)
            .where(NewsStoryModel.source_id.in_(source_ids),
                   NewsLabelModel.topic.in_([topic] if topic else list(Topic)),
                   NewsLabelModel.politics.in_(SHOWN_POLITICS), NewsLabelModel.tone.in_(SHOWN_TONES))
            .order_by(NewsStoryModel.published_at.desc(), NewsStoryModel.id)
            .limit(limit).offset(offset)
        )
        return [(row, Topic(label)) for row, label in await self._session.execute(stmt)]

    async def get(self, story_id: str) -> NewsStoryModel | None:
        return await self._session.get(NewsStoryModel, story_id)

    async def prune(self, cutoff: datetime, source_ids: list[str]) -> None:
        """Remove stories from before `cutoff` and those of sources no longer listed, with their
        pictures and labels. A dropped source's copy would otherwise keep another source's copy out."""
        gone = or_(NewsStoryModel.published_at < cutoff, NewsStoryModel.source_id.not_in(source_ids))
        for table in (NewsImageModel, NewsLabelModel):
            await self._session.execute(
                delete(table).where(table.story_id.in_(select(NewsStoryModel.id).where(gone))))
        await self._session.execute(delete(NewsStoryModel).where(gone))

    # ---- labels -----------------------------------------------------------

    async def unlabelled(self, source_ids: list[str]) -> list[tuple[NewsStoryModel, NewsLabelModel | None]]:
        """Stories still without a label, newest first, each with its failed attempt if there was one."""
        stmt = (
            select(NewsStoryModel, NewsLabelModel)
            .outerjoin(NewsLabelModel, NewsLabelModel.story_id == NewsStoryModel.id)
            .where(NewsStoryModel.source_id.in_(source_ids), NewsLabelModel.topic.is_(None))
            .order_by(NewsStoryModel.published_at.desc(), NewsStoryModel.id)
        )
        return [(story, failed) for story, failed in await self._session.execute(stmt)]

    async def put_label(self, story_id: str, label: StoryLabel, when: datetime) -> None:
        await self._session.merge(NewsLabelModel(story_id=story_id, topic=label.topic, politics=label.politics,
                                                 tone=label.tone, note=label.reason, tried_at=when, failed_for=None))

    async def put_failed_label(self, story_id: str, note: str, when: datetime, *, failed_for: str | None = None) -> None:
        await self._session.merge(NewsLabelModel(story_id=story_id, topic=None, politics=None, tone=None,
                                                 note=note[:300], tried_at=when, failed_for=failed_for))

    # ---- pictures ---------------------------------------------------------

    async def get_image(self, story_id: str) -> NewsImageModel | None:
        return await self._session.get(NewsImageModel, story_id)

    async def put_image(self, story_id: str, content: bytes | None, content_type: str | None) -> None:
        await self._session.merge(NewsImageModel(story_id=story_id, content=content, content_type=content_type,
                                                 fetched_at=datetime.utcnow()))
        await self._session.flush()

    # ---- feeds ------------------------------------------------------------

    async def feed_states(self) -> dict[str, NewsFeedModel]:
        return {row.source_id: row for row in (await self._session.execute(select(NewsFeedModel))).scalars()}

    async def record_visit(self, source_id: str, when: datetime, *, note: str | None) -> None:
        """Remember a visit to a feed; `note` says why it failed, None means it went well."""
        await self._session.merge(NewsFeedModel(source_id=source_id, checked_at=when, ok=note is None,
                                                note=note and note[:300]))
        await self._session.flush()
