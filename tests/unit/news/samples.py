"""Feeds in the three formats the reader accepts, and a site that serves them."""

from datetime import datetime, timedelta
from email.utils import format_datetime

import httpx

NOW = datetime(2026, 12, 29, 12, 0)


def rss_item(title: str, url: str, when: datetime, *, description: str = "", extra: str = "") -> str:
    return (f"<item><title>{title}</title><link>{url}</link><pubDate>{format_datetime(when)}</pubDate>"
            f"<description><![CDATA[{description}]]></description>{extra}</item>")


def rss(*items: str) -> bytes:
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" '
            'xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>A site</title>'
            f'<link>https://site.example</link>{"".join(items)}</channel></rss>').encode()


def atom(url: str, when: datetime, *, title: str = "Physics Joke", content: str = "") -> bytes:
    return ('<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>A comic</title>'
            f'<entry><title>{title}</title><link href="https://site.example/edit" rel="edit"/><link href="{url}"/>'
            f'<updated>{when.isoformat()}Z</updated><summary type="html">{content}</summary></entry></feed>').encode()


def rdf(url: str, when: datetime) -> bytes:
    return ('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>Old style</title></channel>'
            f'<item><title>An RSS 1.0 story</title><link>{url}</link><dc:date>{when.isoformat()}+02:00</dc:date></item>'
            '</rdf:RDF>').encode()


class FakeWeb:
    """Answers the feed reader's requests from a dictionary; everything else is a 404."""

    def __init__(self) -> None:
        self.pages: dict[str, httpx.Response | bytes] = {}
        self.asked: list[str] = []

    def client(self, **kwargs) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._answer), **kwargs)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if not url.endswith("/robots.txt"):
            self.asked.append(url)
        page = self.pages.get(url)
        if page is None:
            return httpx.Response(404)
        return httpx.Response(200, content=page) if isinstance(page, bytes) else page


def days(count: float) -> timedelta:
    return timedelta(days=count)
