"""Paid search is a last resort: only after the free engines find nothing, never past the
monthly cap, never uncounted, and never with the key in a log line."""

import asyncio
import io
import json
import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from agent_system.adapters.outbound.llm import paid_search, tools
from agent_system.adapters.outbound.persistence.database import Base
from agent_system.adapters.outbound.persistence.search_usage_models import (
    SearchUsageModel,
    reserve_search,
)

pytestmark = pytest.mark.unit

KEY = "test-key-not-real"
PAID = [{"title": "Paid page", "href": "https://paid.example.org/a", "body": "text"}]
FREE = [{"title": f"Page {i}", "href": f"https://site{i}.example.org/a", "body": "text"} for i in range(5)]


@pytest.fixture
async def sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


def configure(monkeypatch, sessions, *, key=KEY, cap=3):
    settings = SimpleNamespace(serpapi_api_key=key, serpapi_monthly_cap=cap, web_read_pages=0)
    monkeypatch.setattr("agent_system.composition_root.config.get_settings", lambda: settings)
    monkeypatch.setattr(paid_search, "_session_factory", lambda: sessions)


def free_engines(monkeypatch, results):
    import ddgs

    class Fake:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def text(self, query, max_results, backend): return results

    monkeypatch.setattr(ddgs, "DDGS", Fake)
    monkeypatch.setattr(tools, "RETRY_PAUSE_SECONDS", 0)


async def used(sessions, month=None):
    async with sessions() as s:
        row = await s.execute(select(SearchUsageModel.count).where(SearchUsageModel.month == (month or paid_search.month_key())))
        return row.scalar_one_or_none()


async def test_the_cap_is_never_passed_and_months_are_counted_apart(sessions):
    assert [await reserve_search(sessions, "serpapi", "2026-12", 2) for _ in range(4)] == [1, 2, None, None]
    assert await reserve_search(sessions, "serpapi", "2027-01", 2) == 1
    assert await used(sessions, "2026-12") == 2


async def test_a_cap_of_zero_turns_it_off(sessions):
    assert await reserve_search(sessions, "serpapi", "2026-12", 0) is None
    assert await used(sessions, "2026-12") is None


async def test_turns_at_once_cannot_both_take_the_last_search(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'u.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    got = await asyncio.gather(*[reserve_search(factory, "serpapi", "2026-12", 3) for _ in range(8)], return_exceptions=True)
    granted = [g for g in got if isinstance(g, int)]
    assert len(granted) <= 3
    assert await used(factory, "2026-12") == len(granted)
    await engine.dispose()


async def test_no_key_means_no_search_and_no_count(monkeypatch, sessions):
    configure(monkeypatch, sessions, key=None)

    def fetch(*a): raise AssertionError("must not be called")

    assert await paid_search.paid_search_results("q", 5, fetch=fetch) == []
    assert await used(sessions) is None


async def test_outside_the_app_nothing_is_sent(monkeypatch, sessions):
    configure(monkeypatch, sessions)
    monkeypatch.setattr(paid_search, "_session_factory", lambda: None)

    def fetch(*a): raise AssertionError("an uncounted search must not be sent")

    assert await paid_search.paid_search_results("q", 5, fetch=fetch) == []


async def test_a_count_that_cannot_be_written_means_no_search(monkeypatch, sessions):
    configure(monkeypatch, sessions)

    def broken(): raise RuntimeError("database down")

    monkeypatch.setattr(paid_search, "_session_factory", lambda: broken)

    def fetch(*a): raise AssertionError("an uncounted search must not be sent")

    assert await paid_search.paid_search_results("q", 5, fetch=fetch) == []


async def test_past_the_cap_nothing_is_sent(monkeypatch, sessions):
    configure(monkeypatch, sessions, cap=1)
    calls = []

    def fetch(query, n, key):
        calls.append(query)
        return PAID

    assert await paid_search.paid_search_results("first", 5, fetch=fetch) == PAID
    assert await paid_search.paid_search_results("second", 5, fetch=fetch) == []
    assert calls == ["first"]
    assert await used(sessions) == 1


async def test_a_failed_search_is_empty_and_the_key_is_not_logged(monkeypatch, sessions):
    configure(monkeypatch, sessions)
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record): lines.append(self.format(record))

    handler = Collect(level=logging.DEBUG)
    monkeypatch.setattr(paid_search.logger, "handlers", [handler])
    monkeypatch.setattr(paid_search.logger, "level", logging.DEBUG)

    def fetch(query, n, key): raise RuntimeError(f"GET https://serpapi.com/search.json?api_key={key} failed")

    assert await paid_search.paid_search_results("q", 5, fetch=fetch) == []
    text = "\n".join(lines)
    assert KEY not in text
    assert "paid web search failed (RuntimeError)" in text
    assert await used(sessions) == 1  # counted when sent: never under-counted


def test_the_request_goes_to_serpapi_and_the_answer_is_reshaped():
    seen = {}

    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(request, timeout):
        seen["url"], seen["timeout"] = request.full_url, timeout
        return Response(json.dumps({"organic_results": [
            {"title": "A", "link": "https://a.example.org/x", "snippet": "about a"},
            {"title": "no link"},
            "junk",
            {"title": "B", "link": "https://b.example.org/y"},
        ]}).encode())

    results = paid_search.fetch_serpapi("heat pumps & more", 5, KEY, opener=opener)
    assert results == [
        {"title": "A", "href": "https://a.example.org/x", "body": "about a"},
        {"title": "B", "href": "https://b.example.org/y", "body": ""},
    ]
    assert seen["url"].startswith("https://serpapi.com/search.json?engine=google&q=heat+pumps+%26+more&num=5&api_key=")
    assert seen["timeout"] == paid_search.TIMEOUT_SECONDS


@pytest.mark.parametrize("payload", [None, [], {"error": "Invalid API key."}, {"organic_results": "nope"}])
def test_an_unexpected_answer_is_no_results(payload):
    assert paid_search.organic_results(payload) == []


async def test_the_tool_uses_paid_search_only_when_the_free_engines_find_nothing(monkeypatch, sessions):
    configure(monkeypatch, sessions)
    calls = []

    def fetch(query, n, key):
        calls.append(query)
        return [*PAID, {"title": "bad", "href": "/go/v1/x", "body": ""}]

    monkeypatch.setattr(paid_search, "fetch_serpapi", fetch)
    monkeypatch.setattr(paid_search.paid_search_results, "__defaults__", (fetch,))

    free_engines(monkeypatch, FREE)
    result = await tools.web_search("free works")
    assert len(result.data) == 5
    assert calls == []
    assert await used(sessions) is None

    free_engines(monkeypatch, [])
    result = await tools.web_search("free is empty")
    assert [r["url"] for r in result.data] == ["https://paid.example.org/a"]  # the unusable link is dropped
    assert calls == ["free is empty"]
    assert await used(sessions) == 1
