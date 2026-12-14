"""Search keeps only results whose link can be opened, and tries another engine when one gives none."""

import pytest

from agent_system.adapters.outbound.llm import tools
from agent_system.adapters.outbound.llm.tools import usable_search_results

pytestmark = pytest.mark.unit

GOOD = [{"title": f"Page {i}", "href": f"https://site{i}.example.org/a", "body": "text"} for i in range(5)]
REDIRECTS = [{"title": f"Page {i}", "href": f"/go/v1/AbCd{i}", "body": "text"} for i in range(5)]


def engines(**by_backend):
    tried: list[str] = []

    def search(backend):
        tried.append(backend)
        result = by_backend.get(backend, [])
        if isinstance(result, Exception):
            raise result
        return result

    return search, tried


def test_a_good_first_engine_is_the_only_one_asked():
    search, tried = engines(auto=GOOD)
    assert usable_search_results(search) == GOOD
    assert tried == ["auto"]


def test_relative_redirect_links_are_dropped_and_the_next_engine_is_tried():
    search, tried = engines(auto=REDIRECTS, yahoo=GOOD)
    assert usable_search_results(search) == GOOD
    assert tried == ["auto", "yahoo"]


def test_an_engine_that_raises_is_skipped():
    search, tried = engines(auto=RuntimeError("No results found."), yahoo=RuntimeError("blocked"), bing=GOOD)
    assert usable_search_results(search) == GOOD
    assert tried == ["auto", "yahoo", "bing"]


def test_a_few_usable_results_are_kept_while_more_are_sought_without_repeats():
    search, tried = engines(auto=[GOOD[0], *REDIRECTS], yahoo=[GOOD[0], GOOD[1]], yandex=[GOOD[2], GOOD[3]])
    assert usable_search_results(search) == GOOD[:4]
    assert tried == ["auto", "yahoo", "bing", "yandex"]


def test_too_few_results_are_returned_without_a_second_pass():
    pauses: list[int] = []
    search, tried = engines(google=GOOD[:2])
    assert usable_search_results(search, pause=lambda: pauses.append(1)) == GOOD[:2]
    assert tried == list(tools.SEARCH_BACKENDS)
    assert pauses == []


def test_a_pass_that_finds_nothing_is_followed_by_one_more_after_a_pause():
    pauses: list[int] = []
    calls = {"n": 0}

    def search(backend):
        calls["n"] += 1
        if calls["n"] <= len(tools.SEARCH_BACKENDS):
            raise RuntimeError("No results found.")
        return GOOD

    assert usable_search_results(search, pause=lambda: pauses.append(1)) == GOOD
    assert calls["n"] == len(tools.SEARCH_BACKENDS) + 1
    assert pauses == [1]


def test_nothing_usable_anywhere_is_an_empty_list_after_two_passes():
    pauses: list[int] = []
    search, tried = engines(auto=REDIRECTS, yahoo=[{"title": "x", "href": "javascript:void(0)"}], google=[])
    assert usable_search_results(search, pause=lambda: pauses.append(1)) == []
    assert tried == list(tools.SEARCH_BACKENDS) * 2
    assert pauses == [1]


async def test_the_tool_reports_no_results_when_every_link_is_unusable(monkeypatch):
    import ddgs

    class Fake:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def text(self, query, max_results, backend): return REDIRECTS

    async def no_pages(results): raise AssertionError("no page should be read")

    monkeypatch.setattr(ddgs, "DDGS", Fake)
    monkeypatch.setattr(tools, "RETRY_PAUSE_SECONDS", 0)
    monkeypatch.setattr(tools, "_attach_page_text", no_pages)
    result = await tools.web_search("anything")
    assert result.success
    assert result.data == []
    assert result.message == "No results found for 'anything'."
