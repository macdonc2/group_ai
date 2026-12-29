"""News API: opening the feed collects stories, a later visit serves them, a failing source
does not hurt the others, politics and rage bait are left out, and pictures are our own copies.

The web is replaced at the HTTP client and the model by a function that labels a story from words
in its headline, so the feed reader, the collector, the checker, the database and the routes are
real and no network call happens.
"""

import asyncio
import sqlite3
import time
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.adapters.inbound.api.routes import news as news_routes
from agent_system.adapters.outbound.news import collector, feeds
from agent_system.adapters.outbound.news.checker import StoryChecker
from agent_system.adapters.outbound.web import reader
from agent_system.adapters.outbound.web.page_images import FetchedImage
from agent_system.composition_root.config import Settings
from agent_system.domain.news.models import StoryLabel
from agent_system.domain.news.sources import SOURCE_BY_ID, SOURCES
from tests.unit.news.samples import FakeWeb, atom, days, rss, rss_item

pytestmark = pytest.mark.e2e

API = "/api/v1"
JOKE = "Local goose elected employee of the month"



def label(story) -> StoryLabel:
    return StoryLabel(reason="scripted", topic="ai" if "robot" in story.title else story.usual_topic,
                      politics="central" if "senate" in story.title else "none",
                      tone="rage_bait" if "furious" in story.title else "neutral")


@pytest.fixture
def world(tmp_path, monkeypatch):
    web, now, copied, asked_model = FakeWeb(), datetime.utcnow(), [], []

    async def fake_labels(stories):
        asked_model.extend(story.title for story in stories)
        return [label(story) for story in stories]

    monkeypatch.setattr(news_routes, "make_checker",
                        lambda user_id, api_key, settings: StoryChecker(user_id=user_id, label=fake_labels))

    async def fake_copy(url):
        copied.append(url)
        return FetchedImage(b"\xff\xd8ours", "image/jpeg", 640, 480) if "good" in url else None

    monkeypatch.setattr(feeds, "guarded_client", web.client)
    monkeypatch.setattr(reader, "_robots", {})
    monkeypatch.setattr(collector, "_running", None)
    monkeypatch.setattr(news_routes, "copy_image", fake_copy)
    for source in SOURCES:
        web.pages[source.feed_url] = rss()
    web.pages[SOURCE_BY_ID["quanta"].feed_url] = rss(
        rss_item("A new kind of prime", "https://quanta.example/prime?utm_source=rss", now - days(1),
                 description="<p>Numbers &amp; more</p>", extra='<media:thumbnail url="https://quanta.example/good.jpg"/>'),
        rss_item(JOKE, "https://quanta.example/goose", now - days(3)))
    web.pages[SOURCE_BY_ID["good_news_network"].feed_url] = rss(rss_item(JOKE, "https://gnn.example/goose", now - days(2)))
    web.pages[SOURCE_BY_ID["xkcd"].feed_url] = atom("https://xkcd.example/1", now - days(1 / 24),
                                                    content='&lt;img src="https://xkcd.example/bad.png" title="Ha"/&gt;')
    web.pages[SOURCE_BY_ID["nasa"].feed_url] = httpx.Response(503)
    settings = Settings(openai_api_key="sk-test", database_url=f"sqlite+aiosqlite:///{tmp_path / 'news.db'}", debug=False)
    with TestClient(create_app(settings)) as client:
        boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": "correct-horse-battery"})
        client.headers["Authorization"] = f"Bearer {boot.json()['access_token']}"
        yield SimpleNamespace(client=client, web=web, now=now, copied=copied, settings=settings, asked_model=asked_model,
                              db=tmp_path / "news.db")


def _news(world, **params) -> dict:
    response = world.client.get(f"{API}/news", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_first_visit_collects_and_the_next_one_reads_what_is_stored(world):
    page = _news(world)
    assert [s["title"] for s in page["stories"]] == ["Physics Joke", "A new kind of prime", JOKE]     # the joke once
    assert page["refreshing"] is False
    prime = page["stories"][1]
    assert (prime["source"], prime["summary"], prime["has_image"]) == ("Quanta Magazine", "Numbers & more", True)
    assert prime["published_at"].endswith("Z")
    assert "image_url" not in prime

    asked = len(world.web.asked)
    assert asked == len(SOURCES)
    assert _news(world) == page
    assert len(world.web.asked) == asked                      # nothing was due, not even the failed source


def _quanta(world, *titles):
    world.web.pages[SOURCE_BY_ID["quanta"].feed_url] = rss(
        *(rss_item(title, f"https://quanta.example/{n}", world.now - days(n)) for n, title in enumerate(titles, start=1)))


def test_politics_and_rage_bait_never_reach_the_page_and_a_story_is_labelled_once(world):
    _quanta(world, "A robot learns to knit", "The senate votes on telescopes", "You will be furious about bees")
    page = _news(world)
    assert [s["title"] for s in page["stories"]] == ["Physics Joke", "A robot learns to knit", JOKE]
    assert (page["unchecked"], page["check_problem"]) == (0, None)
    assert [(s["title"], s["source_id"]) for s in _news(world, topic="ai")["stories"]] == [("A robot learns to knit", "quanta")]
    assert sorted(world.asked_model) == sorted(["The senate votes on telescopes", "You will be furious about bees",
                                                "A robot learns to knit", JOKE, "Physics Joke"])


def test_without_a_model_key_nothing_is_shown_and_the_page_says_why(world):
    world.settings.openai_api_key = None
    page = _news(world)
    assert (page["stories"], page["unchecked"], page["refreshing"]) == ([], 3, False)
    assert "API key" in page["check_problem"]
    world.settings.openai_api_key = "sk-test"               # added later: checked at the next visit, no feed is due
    page = _news(world)
    assert (len(page["stories"]), page["unchecked"], page["check_problem"]) == (3, 0, None)


def _another_reader(world) -> dict:
    """Authorization headers of a second, ordinary user."""
    login = {"email": "bob@example.com", "password": "another-horse-battery"}
    user = world.client.post(f"{API}/auth/register", json=login).json()
    world.client.post(f"{API}/auth/users/{user['id']}/verify")
    token = world.client.post(f"{API}/auth/login", json=login).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_saving_and_hiding_are_for_one_person_and_can_be_undone(world):
    comic, prime, joke = _news(world)["stories"]
    bob = _another_reader(world)
    for path in (f"{comic['id']}/saved", f"{prime['id']}/saved", f"{prime['id']}/saved", f"{prime['id']}/hidden"):
        assert world.client.put(f"{API}/news/{path}").status_code == 204

    assert _news(world)["stories"] == [comic, joke]
    saved = world.client.get(f"{API}/news/saved").json()
    assert saved == [prime, comic]               # latest first; hiding does not unsave
    assert world.client.get(f"{API}/news/saved", headers=bob).json() == []
    assert world.client.get(f"{API}/news", headers=bob).json()["stories"] == [comic, prime, joke]

    world.client.delete(f"{API}/news/{comic['id']}/saved", headers=bob)          # not Bob's to undo
    world.client.delete(f"{API}/news/{prime['id']}/hidden")
    world.client.delete(f"{API}/news/{prime['id']}/saved")
    assert _news(world)["stories"] == [comic, prime, joke]
    assert world.client.get(f"{API}/news/saved").json() == [comic]


def test_a_story_the_filter_holds_back_cannot_be_saved_into_view(world):
    _quanta(world, "The senate votes on telescopes")
    _news(world)
    with sqlite3.connect(world.db) as db:
        (held,) = db.execute("select id from news_stories where title like '%senate%'").fetchone()
    for path in (f"{held}/saved", "no-such-story/saved"):
        assert world.client.put(f"{API}/news/{path}").status_code == 404
    assert world.client.get(f"{API}/news/saved").json() == []


def test_a_saved_story_outlives_its_source(world, monkeypatch):
    prime = _news(world)["stories"][1]
    world.client.put(f"{API}/news/{prime['id']}/saved")
    monkeypatch.delitem(SOURCE_BY_ID, "quanta")
    (kept,) = world.client.get(f"{API}/news/saved").json()
    assert (kept["title"], kept["source"]) == ("A new kind of prime", "quanta.example")


def test_topics_and_paging(world):
    _news(world)
    assert [s["source_id"] for s in _news(world, topic="funny")["stories"]] == ["xkcd"]
    assert [s["title"] for s in _news(world, limit=1, offset=1)["stories"]] == ["A new kind of prime"]
    assert world.client.get(f"{API}/news", params={"topic": "politics"}).status_code == 422


def test_a_houston_story_is_only_under_houston_and_politics_is_dropped_there_too(world):
    world.web.pages[SOURCE_BY_ID["houstonia"].feed_url] = rss(
        rss_item("A robot pours coffee in Montrose", "https://houstonia.example/1", world.now - days(1)),
        rss_item("The senate visits Houston", "https://houstonia.example/2", world.now - days(1)))
    assert "A robot pours coffee in Montrose" in [s["title"] for s in _news(world)["stories"]]
    assert [s["title"] for s in _news(world, topic="houston")["stories"]] == ["A robot pours coffee in Montrose"]
    assert _news(world, topic="ai")["stories"] == []


def test_a_stale_feed_is_served_at_once_and_refreshed_behind_it(world, monkeypatch):
    _news(world)
    world.web.pages[SOURCE_BY_ID["quanta"].feed_url] = rss(rss_item("Fresh", "https://quanta.example/fresh", world.now))
    world.settings.news_refresh_hours = 1e-9
    first = _news(world)
    assert "Fresh" not in [s["title"] for s in first["stories"]]
    assert first["refreshing"] is True
    world.settings.news_refresh_hours = 3
    for _ in range(100):
        titles = [s["title"] for s in _news(world)["stories"]]
        if "Fresh" in titles:
            break
        time.sleep(0.02)
    assert titles[0] == "Fresh"
    assert len(titles) == 4


def test_a_source_that_fails_is_reported_and_the_rest_still_arrive(world):
    before = {s["id"]: s for s in world.client.get(f"{API}/news/sources").json()}
    assert before["nasa"]["checked_at"] is None
    _news(world)
    after = {s["id"]: s for s in world.client.get(f"{API}/news/sources").json()}
    assert len(after) == len(SOURCES)
    assert (after["quanta"]["ok"], after["quanta"]["note"]) == (True, None)
    assert after["nasa"]["ok"] is False
    assert "503" in after["nasa"]["note"]


def test_pictures_are_copied_once_and_a_failure_is_not_repeated(world):
    comic, prime, joke = _news(world)["stories"]
    for _ in range(2):
        picture = world.client.get(f"{API}/news/{prime['id']}/image")
        assert (picture.status_code, picture.content, picture.headers["content-type"]) == (200, b"\xff\xd8ours", "image/jpeg")
        assert world.client.get(f"{API}/news/{comic['id']}/image").status_code == 404
    assert world.copied == ["https://quanta.example/good.jpg", "https://xkcd.example/bad.png"]
    assert joke["has_image"] is False
    assert world.client.get(f"{API}/news/{joke['id']}/image").status_code == 404
    assert world.client.get(f"{API}/news/no-such-story/image").status_code == 404


def test_one_hanging_site_does_not_hold_up_the_others(world, monkeypatch):
    read = collector.fetch_feed

    async def hang_on_nasa(source, now):
        await asyncio.sleep(1.5 if source.id == "nasa" else 0)
        return await read(source, now)

    monkeypatch.setattr(collector, "fetch_feed", hang_on_nasa)
    monkeypatch.setattr(news_routes, "_FIRST_WAIT_S", 0.7)
    page = _news(world)
    assert len(page["stories"]) == 3
    assert page["refreshing"] is True


def test_signing_in_is_required(world):
    del world.client.headers["Authorization"]
    for path in ("/news", "/news/sources", "/news/saved", "/news/x/image"):
        assert world.client.get(API + path).status_code == 401
    assert world.client.put(f"{API}/news/x/saved").status_code == 401
    assert world.client.delete(f"{API}/news/x/hidden").status_code == 401
    assert world.web.asked == []
