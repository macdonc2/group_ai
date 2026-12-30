"""The retrieval test set: its shape is enforced, its wording is checked, and it seeds by item id."""

from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agent_system.evals.retrieval_set import (
    COPIED_SHARE,
    MIN_QUERIES,
    RetrievalSet,
    available_sets,
    content_words,
    copied_share,
    load_retrieval_set,
    seed_corpus,
)

pytestmark = pytest.mark.unit


def small(**changes) -> dict:
    """A two-user set with one question of each kind. Invented text."""
    data = {
        "name": "tiny",
        "users": {
            "ada": {"items": [
                {"id": "a1", "text": "The kettle is the blue one on the top shelf."},
                {"id": "a2", "text": "The teapot is the brown one on the bottom shelf."},
                {"id": "a3", "text": "The blue jug holds the wooden spoons."},
                {"id": "a4", "text": "Tea is at four on weekdays."},
                {"id": "a5", "text": "Coffee is at eleven on weekdays."},
            ]},
            "bo": {"items": [{"id": "b1", "text": "My kettle is the green one on the top shelf.", "crowds": "a1"}]},
        },
        "queries": [
            {"id": "q1", "kind": "plain", "text": "When do we stop for tea?", "gold": ["a4"]},
            {"id": "q2", "kind": "hard", "text": "Which one do I boil water in?", "gold": ["a1"], "lookalikes": ["a2", "a3"]},
            {"id": "q3", "kind": "multi", "text": "When are the breaks?", "gold": ["a4", "a5"]},
        ],
    }
    data.update(changes)
    return data


def broken(match: str, **changes):
    with pytest.raises(ValidationError, match=match):
        RetrievalSet.model_validate(small(**changes))


# --- the shipped set ---------------------------------------------------------


def test_the_memory_set_is_big_enough_and_a_third_of_it_is_hard():
    rset = load_retrieval_set("memory")
    r = rset.report()
    assert "memory" in available_sets()
    assert r["ready"], r["shortfalls"]
    assert r["queries"] >= MIN_QUERIES
    assert r["by_kind"]["hard"] * 3 >= r["queries"]
    assert r["by_kind"]["multi"] >= 10
    assert r["items"][rset.asker] >= 200  # enough that the right item has competition


def test_no_question_in_the_memory_set_copies_its_answer_or_names_an_unrelated_look_alike():
    r = load_retrieval_set("memory").report()
    assert r["copied_wording"] == []
    assert r["lookalikes_sharing_no_words"] == []
    assert r["gold_items_reused"] == []  # one question per answer, so no item is counted twice


def test_the_second_user_crowds_the_hard_questions():
    rset = load_retrieval_set("memory")
    other = next(name for name in rset.users if name != rset.asker)
    crowded = {item.crowds for item in rset.users[other].items if item.crowds}
    hard_gold = {q.gold[0] for q in rset.queries if q.kind == "hard"}
    assert len(crowded & hard_gold) >= 25
    assert rset.report()["crowding_items"] >= 30


def test_the_reading_sheet_shows_each_question_with_its_answer_text():
    sheet = RetrievalSet.model_validate(small()).reading_sheet()
    assert "q2 [hard] (draft) Which one do I boil water in?" in sheet
    assert "answer    a1: The kettle is the blue one on the top shelf." in sheet
    assert "look-alike a2: The teapot is the brown one on the bottom shelf." in sheet


# --- what a malformed set is refused for --------------------------------------


def test_a_well_formed_set_loads():
    rset = RetrievalSet.model_validate(small())
    assert rset.asker == "ada"
    assert [q.id for q in rset.active] == ["q1", "q2", "q3"]


def test_structure_is_enforced():
    q = small()["queries"]
    broken("not one of ada's items", queries=[{**q[0], "gold": ["zz"]}])
    broken("not one of ada's items", queries=[{**q[0], "gold": ["b1"]}])  # another user's item is never an answer
    broken("exactly one gold item", queries=[{**q[0], "gold": ["a4", "a5"]}])
    broken("at least two gold items", queries=[{**q[2], "gold": ["a4"]}])
    broken("at least 2 look-alikes", queries=[{**q[1], "lookalikes": ["a2"]}])
    broken("both gold and a look-alike", queries=[{**q[1], "lookalikes": ["a1", "a2"]}])
    broken("only a hard question", queries=[{**q[0], "lookalikes": ["a2", "a3"]}])
    broken("question id q1 is used 2 times", queries=[q[0], q[0]])


def test_item_ids_and_texts_are_unique_and_crowding_points_at_the_asker():
    users = small()["users"]
    twice = {**users, "bo": {"items": [{"id": "a1", "text": "Something else."}]}}
    broken("item id a1 is used 2 times", users=twice)
    same = {**users, "bo": {"items": [{"id": "b1", "text": "tea is at four on weekdays."}]}}
    broken("same text", users=same)
    astray = {**users, "bo": {"items": [{"id": "b1", "text": "Mine is green.", "crowds": "zz"}]}}
    broken("crowds zz", users=astray)


def test_a_dropped_question_leaves_the_run_and_a_small_set_is_not_ready():
    data = small()
    data["queries"][0]["status"] = "dropped"
    data["queries"][1].update(status="kept", realism=4)
    rset = RetrievalSet.model_validate(data)
    r = rset.report()
    assert [q.id for q in rset.active] == ["q2", "q3"]
    assert (r["queries"], r["dropped"], r["unread"], r["rated"]) == (2, 1, 1, 1)
    assert r["ready"] is False
    assert any(str(MIN_QUERIES) in s for s in r["shortfalls"])


# --- wording -----------------------------------------------------------------


def test_content_words_drop_filler_and_plurals():
    assert content_words("When is my sister's birthday?") == {"sister", "birthday"}
    assert content_words("The lemons and the glass") == {"lemon", "glass"}


def test_a_question_that_repeats_its_answer_is_reported():
    data = small()
    data["queries"][0]["text"] = "Is tea at four on weekdays?"
    r = RetrievalSet.model_validate(data).report()
    assert [(c["query"], c["item"]) for c in r["copied_wording"]] == [("q1", "a4")]
    assert copied_share("Is tea at four on weekdays?", "Tea is at four on weekdays.") >= COPIED_SHARE
    assert copied_share("When do we stop for tea?", "Tea is at four on weekdays.") < COPIED_SHARE
    assert copied_share("the of and", "anything") == 0.0


def test_a_look_alike_with_no_shared_words_is_reported():
    data = small()
    data["users"]["ada"]["items"][2]["text"] = "Rain is forecast for Thursday."
    r = RetrievalSet.model_validate(data).report()
    assert r["lookalikes_sharing_no_words"] == [{"query": "q2", "lookalike": "a3"}]


# --- seeding -----------------------------------------------------------------


class FakeGraph:
    def __init__(self):
        self.stored: list[dict] = []
        self.dated: dict[str, str] = {}
        self._database = "neo4j"
        self.driver = SimpleNamespace(session=self._session)

    async def store_message_embedding(self, **kwargs):
        self.stored.append(kwargs)
        return f"node-{len(self.stored)}"

    @asynccontextmanager
    async def _session(self, database=None):
        graph = self

        class Session:
            async def run(self, query, **params):
                graph.dated[params["id"]] = params["ts"]

        yield Session()


class FakeEmbedder:
    def __init__(self):
        self.batches: list[int] = []

    async def embed_batch(self, texts):
        self.batches.append(len(texts))
        return [SimpleNamespace(embedding=[float(len(t))]) for t in texts]


async def test_seeding_stores_each_users_items_under_their_own_id_and_returns_the_id_map():
    rset = RetrievalSet.model_validate(small())
    graph, embedder = FakeGraph(), FakeEmbedder()
    stored = await seed_corpus(rset, graph, embedder, {"ada": "user-a", "bo": "user-b"},
                               now=datetime(2027, 1, 31), batch=2)

    assert set(stored) == {"a1", "a2", "a3", "a4", "a5", "b1"}
    assert len(set(stored.values())) == 6
    assert embedder.batches == [2, 2, 1, 1]
    owners = {s["metadata"]["item"]: s["user_id"] for s in graph.stored}
    assert owners["a1"] == "user-a"
    assert owners["b1"] == "user-b"
    assert len({s["conversation_id"] for s in graph.stored}) == 2  # one seeded conversation per user
    assert graph.dated[stored["a1"]] == "2027-01-01T00:00:00"      # days_ago defaults to 30


async def test_seeding_refuses_a_set_with_a_user_it_has_no_id_for():
    rset = RetrievalSet.model_validate(small())
    with pytest.raises(ValueError, match="no user id given for: bo"):
        await seed_corpus(rset, FakeGraph(), FakeEmbedder(), {"ada": "user-a"})


def test_an_unknown_set_name_says_what_exists():
    with pytest.raises(FileNotFoundError, match="memory"):
        load_retrieval_set("nope")
