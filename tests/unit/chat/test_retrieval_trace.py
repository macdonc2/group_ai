"""Every path that puts fetched text in front of the model records it on the trace the same way:
what was asked, each item in order with its rank, and whether the model was shown it."""

import pytest

from agent_system.adapters.outbound.fsm import nodes
from agent_system.adapters.outbound.llm import tools
from agent_system.adapters.outbound.llm.chat_agent import run_chat_loop
from agent_system.adapters.outbound.llm.context import ContextBundle
from agent_system.adapters.outbound.llm.journal_agent import run_journal_turn
from agent_system.adapters.outbound.llm.recipe_agent import run_pitch_turn
from agent_system.adapters.outbound.llm.tools import ToolResult
from agent_system.adapters.outbound.telemetry import TurnTrace, retrieval_hits
from agent_system.domain.entities import Conversation
from agent_system.domain.value_objects import Message
from tests.unit.chat.test_chat_loop import Fakes, scripted
from tests.unit.chat.test_fsm_untrusted_guard import _ctx
from tests.unit.journal import test_journal_agent as journal
from tests.unit.recipes import test_recipe_agent as recipes

pytestmark = pytest.mark.unit

USER = "11111111-1111-1111-1111-111111111111"

RECALL = {
    "structured_profile": [],
    "people": ["Mara Quill is the user's sister, a potter in Tulsa"],
    "pets": [],
    "semantic_matches": [
        {"id": f"m{i}", "score": round(0.95 - i / 100, 2), "role": "user",
         "content": f"Note number {i}: Mara fired the kiln on day {i}."}
        for i in range(1, 11)
    ],
    "from_knowledge_graph": [{"type": "place", "label": "Tulsa studio on Birch Street"}],
}
# The tool prints the stored fact, the first 8 of the 10 messages and the graph entry.
RECALL_MESSAGE = "\n".join(
    ["**People:**", "  • Mara Quill is the user's sister, a potter in Tulsa"]
    + [f'{i}. (9{i}% match) You said: "Note number {i}: Mara fired the kiln on day {i}."' for i in range(1, 9)]
    + ["- [place] Tulsa studio on Birch Street"])


def web(url="https://kiln.example/hours", **extra):
    return {"title": "Kiln Hours", "url": url, "snippet": "Open Tuesday to Saturday.", **extra}


def only(trace: TurnTrace, source: str) -> dict:
    (found,) = [r for r in trace.retrievals if r["source"] == source]
    return found


# --- the trace itself --------------------------------------------------------


def test_each_item_gets_its_rank_and_the_total_survives_the_cap():
    trace = TurnTrace()
    trace.add_retrieval("tool:example", "kilns", [{"content": f"item {i}"} for i in range(30)], limit=30)
    (r,) = trace.retrievals
    assert (r["total"], len(r["hits"])) == (30, 25)
    assert [h["rank"] for h in r["hits"]] == list(range(1, 26))
    assert r["hits"][0]["content"] == "item 0"


def test_shown_is_decided_from_what_the_model_was_shown():
    shown = 'You said: "Mara   fired the\nKILN on day 3, and it took nine hours."'
    assert retrieval_hits.shown_in(shown, "Mara fired the kiln on day 3, and it took nine hours. Then more.")
    assert not retrieval_hits.shown_in(shown, "Something else entirely was said here about glazes.")
    assert not retrieval_hits.shown_in(shown, "")


def test_recall_items_keep_the_tools_order_and_mark_the_ones_cut_off():
    hits = retrieval_hits.recall_hits(RECALL, RECALL_MESSAGE)
    assert [h["type"] for h in hits] == ["person"] + ["semantic"] * 10 + ["kg:place"]
    assert [h["used_in_prompt"] for h in hits] == [True] + [True] * 8 + [False] * 2 + [True]
    assert hits[1]["id"] == "m1"
    assert hits[1]["score"] == 0.94
    # with no shown text the flag is left off rather than guessed
    assert "used_in_prompt" not in retrieval_hits.recall_hits(RECALL)[0]


def test_a_web_result_that_never_became_a_passage_is_marked_not_shown():
    bundle = ContextBundle(USER)
    items = [web(page_text="Open Tuesday to Saturday, ten to six."), web(url="ftp://bad.example/x")]
    hits = retrieval_hits.web_result_hits(items, bundle.add_web_results(items))
    assert [(h["id"], h["used_in_prompt"], h["page_read"]) for h in hits] == [("w1", True, True), (None, False, False)]
    assert hits[0]["content"].startswith("Open Tuesday")
    assert retrieval_hits.web_page_hits("https://x.example", None)[0]["used_in_prompt"] is False


# --- the tool loop -----------------------------------------------------------


async def test_loop_recall_is_recorded_as_a_retrieval():
    fakes = Fakes(recall_about_topic=ToolResult(success=True, data=RECALL, message=RECALL_MESSAGE))
    model, _, _ = scripted(("recall_about_topic", {"topic": "Mara"}), "Mara is your sister.")
    trace = TurnTrace()
    await run_chat_loop("who is Mara?", deps=fakes.deps(trace=trace), model=model)

    r = only(trace, "tool:recall_about_topic")
    assert (r["query"], r["total"]) == ("Mara", 12)
    assert sum(h["used_in_prompt"] for h in r["hits"]) == 10
    assert [h["rank"] for h in r["hits"]][:3] == [1, 2, 3]


async def test_loop_recall_that_finds_nothing_is_still_recorded_and_a_failure_is_not():
    empty = Fakes(recall_about_topic=ToolResult(success=True, data=None, message="No information found about 'Zed'."))
    model, _, _ = scripted(("recall_about_topic", {"topic": "Zed"}), "I have nothing on Zed.")
    trace = TurnTrace()
    await run_chat_loop("who is Zed?", deps=empty.deps(trace=trace), model=model)
    assert only(trace, "tool:recall_about_topic")["hits"] == []

    failing = Fakes(recall_about_topic=ToolResult(success=False, data=None, message="graph is down"))
    model, _, _ = scripted(("recall_about_topic", {"topic": "Zed"}), "I could not look.")
    trace = TurnTrace()
    await run_chat_loop("who is Zed?", deps=failing.deps(trace=trace), model=model)
    assert trace.retrievals == []
    assert trace.tool_calls[0]["success"] is False


async def test_loop_web_search_page_read_and_docs_are_recorded():
    fakes = Fakes(
        web_search=ToolResult(success=True, message="Found 2 results",
                              data=[web(page_text="Open Tuesday to Saturday, ten to six."), web(url="ftp://bad.example/x")]),
        read_webpage=ToolResult(success=True, message="Page fetched",
                                data={"url": "https://kiln.example/about", "text": "A shared studio.", "status": "ok"}),
        search_internal_docs=ToolResult(success=True, message="Found 4", data=[
            {"title": f"Section {i}", "content": f"Text of section {i}.", "score": 5 - i} for i in range(4)]),
    )
    model, _, _ = scripted(("web_search", {"query": "kiln hours"}), ("read_webpage", {"url": "https://kiln.example/about"}),
                           ("search_internal_docs", {"query": "calendar sync"}), "Done.")
    trace = TurnTrace()
    await run_chat_loop("when is the kiln open?", deps=fakes.deps(trace=trace), model=model)

    search = only(trace, "tool:web_search")
    assert search["query"] == "kiln hours"
    assert [(h["url"], h["used_in_prompt"]) for h in search["hits"]] == [
        ("https://kiln.example/hours", True), ("ftp://bad.example/x", False)]
    page = only(trace, "tool:read_webpage")
    assert (page["hits"][0]["id"], page["hits"][0]["content"]) == ("p1", "A shared studio.")
    docs = only(trace, "tool:search_internal_docs")
    assert [h["used_in_prompt"] for h in docs["hits"]] == [True, True, True, False]  # the loop shows three


# --- the state machine -------------------------------------------------------


async def test_state_machine_records_the_same_tools(monkeypatch):
    async def fake_search(query: str, num_results: int = 5):
        return tools.ToolResult(success=True, message="Found 2 results",
                                data=[web(page_text="Open Tuesday to Saturday."), web(url="javascript:alert(1)")])

    async def fake_docs(query: str, max_sections: int = 3):
        return tools.ToolResult(success=True, message="Found 1",
                                data=[{"title": "Calendar", "content": "How sync works.", "score": 3}])

    async def fake_recall(**kwargs):
        return tools.ToolResult(success=True, data=RECALL, message=RECALL_MESSAGE)

    monkeypatch.setitem(tools.AVAILABLE_TOOLS["web_search"], "function", fake_search)
    monkeypatch.setitem(tools.AVAILABLE_TOOLS["search_internal_docs"], "function", fake_docs)
    monkeypatch.setitem(tools.AVAILABLE_TOOLS["recall_about_topic"], "function", fake_recall)
    ctx = _ctx()
    for name, args in (("web_search", {"query": "kiln hours"}), ("search_internal_docs", {"query": "calendar"}),
                       ("recall_about_topic", {"topic": "Mara"})):
        ctx.state.tool_name, ctx.state.tool_arguments = name, args
        await nodes.ExecuteTool().run(ctx)

    trace = ctx.deps.trace
    assert [r["source"] for r in trace.retrievals] == [
        "tool:web_search", "tool:search_internal_docs", "tool:recall_about_topic"]
    assert [h["used_in_prompt"] for h in only(trace, "tool:web_search")["hits"]] == [True, False]
    assert only(trace, "tool:search_internal_docs")["query"] == "calendar"
    recall = only(trace, "tool:recall_about_topic")
    assert (recall["query"], recall["total"]) == ("Mara", 12)
    assert sum(h["used_in_prompt"] for h in recall["hits"]) == 10


async def test_state_machine_records_a_recall_that_found_nothing(monkeypatch):
    async def fake_recall(**kwargs):
        return tools.ToolResult(success=True, data=None, message="No information found about 'Zed'.")

    monkeypatch.setitem(tools.AVAILABLE_TOOLS["recall_about_topic"], "function", fake_recall)
    ctx = _ctx()
    ctx.state.tool_name, ctx.state.tool_arguments = "recall_about_topic", {"topic": "Zed"}
    await nodes.ExecuteTool().run(ctx)
    r = only(ctx.deps.trace, "tool:recall_about_topic")
    assert (r["total"], r["hits"]) == (0, [])


def test_the_used_in_prompt_limit_is_the_one_the_prompt_uses():
    conversation = Conversation.create(user_id=_ctx().state.user.id)
    assert nodes.related_history_limit(conversation) == 5
    conversation = conversation.add_message(Message.user("first")).add_message(Message.assistant("reply"))
    assert nodes.related_history_limit(conversation) == 10


# --- journal and recipes -----------------------------------------------------


async def test_read_journal_records_the_entries_it_returned():
    trace = TurnTrace()
    model, _ = journal.scripted(("read_journal", {"search": "Sam"}), "Sam was promoted on the 10th.")
    await run_journal_turn("when did I mention Sam?", deps=journal.deps(trace=trace), model=model)

    r = only(trace, "tool:read_journal")
    assert r["query"] == "search=Sam"
    assert [(h["name"], h["content"], h["used_in_prompt"]) for h in r["hits"]] == [
        ("2026-11-10 08:00 AM", "Sam got the promotion.", True)]


async def test_search_cookbook_records_the_recipes_in_rank_order():
    trace = TurnTrace()
    model, _ = recipes.scripted(("search_cookbook", {"query": "lime"}), recipes.sheet({"source": "cookbook", "ref": "C1"}))
    await run_pitch_turn(deps=recipes.deps(trace=trace), model=model)

    r = only(trace, "tool:search_cookbook")
    assert r["query"] == "lime"
    assert r["hits"]
    assert all(h["type"] == "recipe" and h["name"] and h["used_in_prompt"] for h in r["hits"])
    assert r["hits"][0]["rank"] == 1


async def test_recipes_web_search_is_recorded_too():
    trace = TurnTrace()
    model, _ = recipes.scripted(("search_web", {"query": "fried rice"}), recipes.sheet({"source": "web", "ref": "W1"}))
    await run_pitch_turn(deps=recipes.deps(trace=trace), model=model)
    r = only(trace, "tool:search_web")
    assert r["query"] == "fried rice"
    assert r["hits"]
    assert r["hits"][0]["used_in_prompt"] is True
