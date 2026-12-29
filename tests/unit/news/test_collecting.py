"""What counts as a duplicate, when a source is due, and what old stories leave behind."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from agent_system.adapters.outbound.news.collector import due_sources
from agent_system.adapters.outbound.persistence.news_models import NewsLabelModel, NewsMarkModel
from agent_system.adapters.outbound.persistence.news_repository import SQLAlchemyNewsRepository
from agent_system.domain.news.dedupe import title_key, url_key
from agent_system.domain.news.models import Mark, Story, StoryLabel, Topic
from agent_system.domain.news.sources import SOURCES
from tests.unit.news.samples import NOW, days

pytestmark = pytest.mark.unit

IDS = [source.id for source in SOURCES]


LABEL = StoryLabel(reason="plain", topic="science", politics="none", tone="neutral")


async def _label_all(repo, sources=IDS):
    for row, _ in await repo.unlabelled(sources):
        await repo.put_label(row.id, LABEL, NOW)


def _story(source: str, title: str, url: str, age: float = 1) -> Story:
    return Story(source_id=source, title=title, url=url, published_at=NOW - days(age))


def test_the_same_page_has_one_key_and_different_pages_do_not():
    page = url_key("https://www.a.example/x/?id=7&utm_source=rss#top")
    assert page == url_key("http://a.example/x?id=7")
    assert page != url_key("https://a.example/x?id=8")
    assert url_key("https://a.example/x?b=2&a=1") == url_key("https://a.example/x?a=1&b=2")
    assert title_key("Whale’s Song, Decoded at Last!") == title_key("whales song decoded at last")
    assert title_key("Weekly roundup") is None


async def test_a_story_is_stored_once_across_visits_and_sources(async_session):
    repo = SQLAlchemyNewsRepository(async_session)
    headline = "Otters learn to use a vending machine"
    assert await repo.add_new([_story("nasa", headline, "https://a.example/otters?utm_medium=rss"),
                               _story("nasa", "Again", "https://a.example/otters")], NOW) == 1
    assert await repo.add_new([_story("nasa", headline, "https://a.example/otters")], NOW) == 0            # next visit
    assert await repo.add_new([_story("sciencedaily", headline.upper(), "https://b.example/9")], NOW) == 0  # other source
    assert await repo.add_new([_story("nasa", headline, "https://a.example/otters-2")], NOW) == 1           # its own column
    await _label_all(repo)
    assert [row.source_id for row, _ in await repo.latest(IDS, limit=10)] == ["nasa", "nasa"]


async def test_old_and_dropped_stories_go_with_their_pictures(async_session):
    repo = SQLAlchemyNewsRepository(async_session)
    await repo.add_new([_story("nasa", "New", "https://a.example/1"), _story("nasa", "Old", "https://a.example/2", 40)], NOW)
    await repo.add_new([_story("dropped", "Dropped", "https://a.example/3", 2)], NOW)
    await _label_all(repo, [*IDS, "dropped"])
    new, dropped, old = [row for row, _ in await repo.latest([*IDS, "dropped"], limit=10)]
    for row in (new, dropped, old):
        await repo.put_image(row.id, b"x", "image/png")
    gone, new_id = [old.id, dropped.id], new.id
    async_session.expunge_all()
    await repo.prune(NOW - days(30), IDS)
    assert [row.id for row, _ in await repo.latest([*IDS, "dropped"], limit=10)] == [new_id]
    assert [await repo.get_image(story_id) for story_id in gone] == [None, None]
    assert await repo.get_image(new_id) is not None
    assert (await async_session.execute(select(NewsLabelModel.story_id))).scalars().all() == [new_id]


async def test_a_saved_story_is_kept_until_nobody_has_it_saved(async_session):
    repo = SQLAlchemyNewsRepository(async_session)
    await repo.add_new([_story("nasa", "Saved", "https://a.example/1", 40), _story("nasa", "Hidden", "https://a.example/2", 40),
                        _story("dropped", "Dropped", "https://a.example/3", 2)], NOW)
    await _label_all(repo, [*IDS, "dropped"])
    ids = {row.title: row.id for row, _ in await repo.latest([*IDS, "dropped"], limit=10)}
    for title, mark in {"Saved": Mark.SAVED, "Hidden": Mark.HIDDEN, "Dropped": Mark.SAVED}.items():
        await repo.put_mark("alice", ids[title], mark, NOW)
    await repo.put_mark("bob", ids["Saved"], Mark.HIDDEN, NOW)
    await repo.prune(NOW - days(30), IDS)
    assert {row.title for row, _ in await repo.saved("alice")} == {"Saved", "Dropped"}
    marks = select(NewsMarkModel.story_id).where(NewsMarkModel.mark == Mark.HIDDEN)
    assert (await async_session.execute(marks)).scalars().all() == [ids["Saved"]]      # the expired story's went with it
    await repo.drop_mark("alice", ids["Saved"], Mark.SAVED)
    await repo.prune(NOW - days(30), IDS)
    assert [row.title for row, _ in await repo.saved("alice")] == ["Dropped"]
    assert await repo.get(ids["Saved"]) is None


async def test_only_labelled_stories_that_pass_are_shown_under_their_own_topic(async_session):
    repo = SQLAlchemyNewsRepository(async_session)
    await repo.add_new([_story("nasa", title, f"https://a.example/{title}") for title in
                        ("fine", "robot", "vote", "outrage", "failed", "waiting")], NOW)
    ids = {row.title: row.id for row, _ in await repo.unlabelled(IDS)}
    for title, change in {"fine": {}, "robot": {"topic": "ai"}, "vote": {"politics": "central"},
                          "outrage": {"tone": "rage_bait"}}.items():
        await repo.put_label(ids[title], StoryLabel(**{**LABEL.model_dump(), **change}), NOW)
    await repo.put_failed_label(ids["failed"], "why", NOW)
    assert {row.title: topic for row, topic in await repo.latest(IDS, limit=10)} == {"fine": "science", "robot": "ai"}
    assert [row.title for row, _ in await repo.latest(IDS, limit=10, topic=Topic.AI)] == ["robot"]
    assert {row.title: failed and failed.note for row, failed in await repo.unlabelled(IDS)} == {"failed": "why", "waiting": None}


def test_each_source_is_due_on_its_own_clock():
    hour = days(1 / 24)
    states = {source.id: SimpleNamespace(checked_at=NOW - hour, ok=True) for source in SOURCES}
    states["nasa"] = SimpleNamespace(checked_at=NOW - 3 * hour, ok=True)       # interval passed
    states["xkcd"] = SimpleNamespace(checked_at=NOW - hour, ok=False)          # failed, retried sooner
    del states["quanta"]                                                       # never read
    assert {source.id for source in due_sources(states, NOW, 3)} == {"nasa", "xkcd", "quanta"}
    assert due_sources({}, NOW, 0) == []
