"""Fetch one RSS or Atom feed and read its entries into `Story` objects.

The fetch follows the app's guarded reader rules: public addresses only (`url_guard`),
robots.txt honoured, an honest User-Agent, no attempt to get past a block. The entries are
read by code, no model sees them, and only plain text and http(s) addresses come out.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

from agent_system.adapters.outbound.web.reader import TIMEOUT, USER_AGENT, _allowed
from agent_system.adapters.outbound.web.url_guard import BlockedURL, guarded_client
from agent_system.domain.news.models import NewsSource, Story

MAX_FEED_BYTES = 8_000_000
MAX_STORIES = 30          # newest entries taken from one feed per visit; some feeds list their whole archive
MAX_AGE_DAYS = 30         # older entries are ignored, and stored stories are removed at the same age
TITLE_CHARS = 300
SUMMARY_CHARS = 500
URL_CHARS = 2000

_ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5"
# What WordPress adds after an excerpt: "The post X appeared first on Y." and "…read more".
_WORDPRESS_TAIL = re.compile(r"\s*(?:The post .{1,400}? (?:first appeared|appeared first) on .{1,200}|(?<=…)\s*read more)$",
                             re.DOTALL)


class FeedError(Exception):
    """Why a feed gave no stories, in words fit to show the person."""


async def fetch_feed(source: NewsSource, now: datetime) -> list[Story]:
    """The feed's recent stories, newest first. Raises `FeedError` with the reason."""
    try:
        async with guarded_client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT, "Accept": _ACCEPT},
                                  follow_redirects=True) as client:
            if not await _allowed(client, source.feed_url):
                raise FeedError("The site asks automated readers not to read this feed.")
            async with client.stream("GET", source.feed_url) as response:
                if response.status_code in (401, 403, 429):
                    raise FeedError(f"The site refused the request ({response.status_code}).")
                if response.status_code >= 400:
                    raise FeedError(f"The site answered with an error ({response.status_code}).")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_FEED_BYTES:
                        raise FeedError("The feed is too large to read.")
    except BlockedURL:
        raise FeedError("The feed's address could not be found or is not public.") from None
    except httpx.HTTPError as exc:
        raise FeedError(f"The feed could not be fetched ({type(exc).__name__}).") from None
    return parse_feed(bytes(body), source, now)


def parse_feed(content: bytes, source: NewsSource, now: datetime) -> list[Story]:
    """Read RSS 2.0, RSS 1.0 or Atom. An entry without a title, a web address or a readable
    date is left out. Raises `FeedError` when the document is not a feed."""
    if b"<!ENTITY" in content:           # no real feed defines its own; it is how XML bombs are built
        raise FeedError("The feed contains markup the app does not accept.")
    try:
        root = ET.fromstring(content.lstrip())
    except (ET.ParseError, ValueError, LookupError):
        raise FeedError("The address did not return a readable feed.") from None
    if _name(root) not in ("rss", "rdf", "feed"):
        raise FeedError("The address did not return a feed.")
    found = [story for node in root.iter() if _name(node) in ("item", "entry")
             if (story := _story(node, source, now)) is not None]
    recent = [story for story in found if story.published_at >= now - timedelta(days=MAX_AGE_DAYS)]
    return sorted(recent, key=lambda story: story.published_at, reverse=True)[:MAX_STORIES]


def _name(node: ET.Element) -> str:
    """The tag without its namespace: feeds disagree about namespaces far more than about names."""
    return str(node.tag).rsplit("}", 1)[-1].lower()


def _story(node: ET.Element, source: NewsSource, now: datetime) -> Story | None:
    title = _text(_first(node, "title"))[:TITLE_CHARS]
    url = _web_address(_link(node), source.feed_url)
    published = _date(_first(node, "pubdate", "published", "date", "updated"))
    if not title or url is None or published is None:
        return None
    short, full = _first(node, "description", "summary"), _first(node, "encoded", "content")
    body = BeautifulSoup(f"{short} {full}", "html.parser")
    picture = next((img for img in body.find_all("img") if img.get("src") and img.get("width") not in ("0", "1")), None)
    summary = _text(short) or _text(full)
    if not summary and picture is not None:                     # a comic: its words are on the picture
        summary = _text(str(picture.get("title") or picture.get("alt") or ""))
    return Story(source_id=source.id, title=title, url=url, summary=_clip(summary, SUMMARY_CHARS),
                 image_url=_image(node, picture, source.feed_url), published_at=min(published, now))


def _first(node: ET.Element, *names: str) -> str:
    """The text of the first direct child, in the order the names are given, that has any.
    `media:` elements reuse the names title, description and content, so they do not count."""
    for name in names:
        for child in node:
            if _name(child) == name and "search.yahoo.com/mrss" not in str(child.tag):
                text = "".join(child.itertext()).strip()
                if text:
                    return text
    return ""


def _link(node: ET.Element) -> str:
    guid = ""
    for child in node:
        name = _name(child)
        if name == "link":
            if child.get("href") and child.get("rel", "alternate") == "alternate":      # Atom
                return str(child.get("href"))
            if child.text and child.text.strip():                                       # RSS
                return child.text
        elif name == "guid" and child.get("isPermaLink", "true").lower() == "true":
            guid = child.text or ""
    return guid


def _web_address(value: str, base: str) -> str | None:
    if not value.strip():
        return None
    try:
        url = urljoin(base, value.strip())
        parts = urlsplit(url)
        usable = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return None
    return url if usable and len(url) <= URL_CHARS and not any(ch.isspace() for ch in url) else None


def _date(value: str) -> datetime | None:
    """A feed date as naive UTC. RSS uses the email format, Atom ISO 8601; feeds mix them up."""
    for read in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            when = read(value.strip())
            return when.astimezone(UTC).replace(tzinfo=None) if when.tzinfo else when
        except (ValueError, TypeError, IndexError, OverflowError):
            continue
    return None


def _images_offered(node: ET.Element) -> Iterator[tuple[int, str]]:
    """Pictures the entry names as its own (`media:content`, `media:thumbnail`, `enclosure`), with their width."""
    for child in node.iter():
        name, url, kind = _name(child), child.get("url"), child.get("type", "")
        if not url:
            continue
        is_picture = kind.startswith("image/") or child.get("medium") == "image"
        if name == "thumbnail" or (name in ("content", "enclosure") and is_picture):
            width = child.get("width", "")
            yield (int(width) if width.isascii() and width.isdigit() else 0), url


def _image(node: ET.Element, in_text: Tag | None, base: str) -> str | None:
    offered = max(_images_offered(node), key=lambda pair: pair[0], default=None)
    if offered is not None:
        return _web_address(offered[1], base)
    return _web_address(str(in_text.get("src")), base) if in_text is not None else None


def _text(markup: str) -> str:
    """Plain text on one line."""
    soup = BeautifulSoup(markup, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return _WORDPRESS_TAIL.sub("", " ".join(soup.get_text(" ").split()))


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"
