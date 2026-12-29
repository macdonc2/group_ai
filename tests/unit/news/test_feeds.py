"""Reading a feed: the formats, the text and picture that come out, and what is refused."""

import httpx
import pytest

from agent_system.adapters.outbound.news import feeds
from agent_system.adapters.outbound.news.feeds import MAX_STORIES, FeedError, fetch_feed, parse_feed
from agent_system.adapters.outbound.web import reader
from agent_system.domain.news.sources import SOURCE_BY_ID, SOURCES
from tests.unit.news.samples import NOW, FakeWeb, atom, days, rdf, rss, rss_item

pytestmark = pytest.mark.unit

SOURCE = SOURCE_BY_ID["quanta"]


def test_an_rss_item_becomes_plain_text_with_its_widest_picture():
    [story] = parse_feed(rss(rss_item(
        "Fish &amp;amp; Chips <![CDATA[&#8216;solved&#8217;]]>", "https://a.example/fish", NOW - days(1),
        description="<p>Two <b>big</b> steps.<script>alert(1)</script></p><p>The post Fish appeared first on A.</p>",
        extra='<media:content url="https://a.example/s.jpg" medium="image" width="100"><media:title>Not the title</media:title>'
              '</media:content><media:content url="https://a.example/l.jpg" medium="image" width="900"/>'
              '<media:content url="https://a.example/film.mp4" type="video/mp4" width="4000"/>')), SOURCE, NOW)
    assert (story.title, story.summary) == ("Fish & Chips ‘solved’", "Two big steps.")
    assert story.image_url == "https://a.example/l.jpg"
    assert (story.source_id, story.published_at) == ("quanta", NOW - days(1))


def test_a_read_more_link_is_not_part_of_the_summary():
    [story] = parse_feed(rss(rss_item("Radio", "https://a.example/r", NOW, description="It has Wi-Fi <a>…read more</a>")), SOURCE, NOW)
    assert story.summary == "It has Wi-Fi …"


def test_a_comic_in_atom_uses_the_words_on_its_picture():
    content = '&lt;img src="https://a.example/c.png" title="Hover joke" alt="Physics Joke"/&gt;'
    [story] = parse_feed(atom("https://a.example/1", NOW - days(1), content=content), SOURCE, NOW)
    assert (story.url, story.summary, story.image_url) == ("https://a.example/1", "Hover joke", "https://a.example/c.png")


def test_rss_1_is_read_and_its_time_zone_is_converted():
    [story] = parse_feed(rdf("https://a.example/old", NOW - days(1)), SOURCE, NOW)
    assert story.published_at == NOW - days(1) - days(2 / 24)


def test_only_recent_dated_entries_with_a_web_address_are_kept_newest_first():
    items = [rss_item(f"Story {n}", f"https://a.example/{n}", NOW - days(n / 10)) for n in range(MAX_STORIES + 5)]
    stories = parse_feed(rss(
        rss_item("Too old", "https://a.example/old", NOW - days(31)),
        rss_item("Script address", "javascript:alert(1)", NOW),
        rss_item("From the future", "https://a.example/future", NOW + days(2)),
        "<item><title>No date</title><link>https://a.example/undated</link></item>", *reversed(items)), SOURCE, NOW)
    titles = [story.title for story in stories]
    assert len(titles) == MAX_STORIES
    assert set(titles[:2]) == {"From the future", "Story 0"}
    assert titles[2:4] == ["Story 1", "Story 2"]
    assert max(story.published_at for story in stories) == NOW


@pytest.mark.parametrize("content", [
    b"<html><body>Please log in</body></html>", b"not xml", b"",
    b'<!DOCTYPE r [<!ENTITY a "ha">]><rss><channel><item><title>&a;</title></item></channel></rss>',
])
def test_anything_that_is_not_a_safe_feed_is_refused(content):
    with pytest.raises(FeedError):
        parse_feed(content, SOURCE, NOW)


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(feeds, "guarded_client", fake.client)
    monkeypatch.setattr(reader, "_robots", {})
    return fake


async def test_a_feed_is_fetched_and_a_refusal_says_why(web, monkeypatch):
    web.pages[SOURCE.feed_url] = rss(rss_item("A story", "https://a.example/1", NOW))
    assert [story.title for story in await fetch_feed(SOURCE, NOW)] == ["A story"]

    web.pages[SOURCE.feed_url] = httpx.Response(403)
    with pytest.raises(FeedError, match="refused"):
        await fetch_feed(SOURCE, NOW)

    web.pages[SOURCE.feed_url] = b"x" * 200
    monkeypatch.setattr(feeds, "MAX_FEED_BYTES", 100)
    with pytest.raises(FeedError, match="too large"):
        await fetch_feed(SOURCE, NOW)


async def test_robots_txt_is_honoured(web):
    web.pages["https://www.quantamagazine.org/robots.txt"] = b"User-agent: *\nDisallow: /feed/"
    with pytest.raises(FeedError, match="asks automated readers"):
        await fetch_feed(SOURCE, NOW)
    assert web.asked == []


def test_the_source_list_is_well_formed():
    assert len(SOURCE_BY_ID) == len(SOURCES)
    assert all(source.feed_url.startswith("https://") and len(source.id) <= 40 for source in SOURCES)
