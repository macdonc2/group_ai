"""Trace review API: the queue of conversations, reading one whole, saving and removing a
review, the first turn that went wrong, the summary, renaming a failure mode, the carry-over
of reviews made turn by turn, and that one admin cannot read or review another's turns.

Traces are written straight into the database; no model or network call happens.
"""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta

import pytest
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.composition_root.config import Settings, get_settings

pytestmark = pytest.mark.e2e

API = "/api/v1"
PASSWORD = "correct-horse-battery"
REVIEW = f"{API}/evals/review"
RUNNING = "c:chat:conv-running"      # a three-turn chat
SOLO = "c:chat:conv-solo"            # a one-turn chat
JOURNAL = "c:journal:journal:2026-11-29"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _stamp(minutes_ago: int) -> str:
    return (datetime.utcnow() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S.%f")


def _add_trace(db_path, trace_id: str, user_id: str, *, conversation: str = "conv-solo", source: str = "chat",
               minutes_ago: int = 5, error: str | None = None, tools: tuple[str, ...] = ()) -> None:
    trace = {"user_input": f"question {trace_id}", "response": f"answer {trace_id}", "error": error,
             "tool_calls": [{"tool": t, "arguments": {}, "result": "ok", "success": True} for t in tools]}
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO turn_traces (id, user_id, conversation_id, source, user_input, path, trace, total_ms, "
            "input_tokens, output_tokens, cost_usd, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (trace_id, user_id, conversation, source, trace["user_input"], "[]", json.dumps(trace), 1200.0, 10, 5, 0.01,
             _stamp(minutes_ago)),
        )


def _add_turn_review(db_path, trace_id: str, user_id: str, passed: bool | None, note: str, modes: list[str]) -> None:
    """A review of a single turn, as the first version of the screen saved them."""
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO trace_reviews (id, trace_id, user_id, passed, note, failure_modes, created_at, updated_at) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (str(uuid.uuid4()), trace_id, user_id, passed, note, json.dumps(modes), _stamp(3), _stamp(3)))


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two admins, Alice and Mallory, and an ordinary user, Bob. Alice has a three-turn chat, a
    one-turn chat, a journal day and two recipe pitches."""
    monkeypatch.setenv("SECRET_KEY", "k" * 48)
    get_settings.cache_clear()
    db_path = tmp_path / "review.db"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{db_path}", debug=False)
    with TestClient(create_app(settings)) as client:
        boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD}).json()
        alice, alice_id = boot["access_token"], boot["user"]["id"]
        ids = {}
        for name in ("mallory", "bob"):
            user = client.post(f"{API}/auth/register", json={"email": f"{name}@example.com", "password": PASSWORD},
                               headers=_bearer(alice)).json()
            ids[name] = user["id"]
        with sqlite3.connect(db_path) as db:
            db.execute("UPDATE users SET is_superuser = 1 WHERE id = ?", (ids["mallory"],))
        tokens = {name: client.post(f"{API}/auth/login", json={"email": f"{name}@example.com", "password": PASSWORD})
                  .json()["access_token"] for name in ids}
        _add_trace(db_path, "run-1", alice_id, conversation="conv-running", minutes_ago=60)
        _add_trace(db_path, "run-2", alice_id, conversation="conv-running", minutes_ago=58, tools=("web_search",))
        _add_trace(db_path, "run-3", alice_id, conversation="conv-running", minutes_ago=56, error="timeout")
        _add_trace(db_path, "solo-1", alice_id, minutes_ago=40, tools=("show_map", "web_search"))
        _add_trace(db_path, "jour-1", alice_id, conversation="journal:2026-11-29", source="journal", minutes_ago=30)
        _add_trace(db_path, "pitch-1", alice_id, conversation="recipes", source="recipes", minutes_ago=20)
        _add_trace(db_path, "pitch-2", alice_id, conversation="recipes", source="recipes", minutes_ago=10)
        _add_trace(db_path, "mal-1", ids["mallory"], conversation="conv-running", minutes_ago=5)
        yield {"client": client, "alice": _bearer(alice), "mallory": _bearer(tokens["mallory"]),
               "bob": _bearer(tokens["bob"]), "db_path": db_path, "alice_id": alice_id}
    get_settings.cache_clear()


def _queue(world, who: str = "alice", **params) -> dict:
    r = world["client"].get(f"{REVIEW}/queue", params=params, headers=world[who])
    assert r.status_code == 200, r.text
    return r.json()


def _ids(world, who: str = "alice", **params) -> list[str]:
    return [item["id"] for item in _queue(world, who, **params)["items"]]


def _unit(world, unit_id: str, who: str = "alice"):
    return world["client"].get(f"{REVIEW}/unit", params={"id": unit_id}, headers=world[who])


def _save(world, unit_id: str, who: str = "alice", **body):
    return world["client"].put(f"{REVIEW}/unit", params={"id": unit_id}, json=body, headers=world[who])


def test_queue_groups_turns_into_conversations_and_leaves_one_shot_turns_alone(world):
    queue = _queue(world, order="recent")
    assert [item["id"] for item in queue["items"]] == ["t:pitch-2", "t:pitch-1", JOURNAL, SOLO, RUNNING]
    assert (queue["total"], queue["window_units"], queue["window_turns"]) == (5, 5, 7)
    by_id = {item["id"]: item for item in queue["items"]}
    running = by_id[RUNNING]
    assert (running["kind"], running["turns"], running["tools"], running["errors"]) == ("conversation", 3, 1, 1)
    assert running["title"] == "question run-1"          # named by how the conversation opened
    assert running["error"] == "timeout"
    assert by_id["t:pitch-1"]["kind"] == "turn"
    assert by_id[SOLO]["tools"] == 2
    assert _ids(world, order="recent", source="journal") == [JOURNAL]


def test_random_order_is_the_same_on_every_request(world):
    first = _ids(world)
    assert first == _ids(world)
    assert sorted(first) == sorted([RUNNING, SOLO, JOURNAL, "t:pitch-1", "t:pitch-2"])


def _add_check(db_path, trace_id: str, user_id: str, flags: list[str]) -> None:
    """What the per-turn checks would have stored when the trace was saved."""
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO turn_checks (trace_id, user_id, flags, stats, created_at) VALUES (?, ?, ?, ?, ?)",
                   (trace_id, user_id, json.dumps(flags), "{}", _stamp(1)))


def test_flagged_order_puts_what_a_check_flagged_first_and_keeps_the_rest_shuffled(world):
    shuffled = _ids(world)
    _add_check(world["db_path"], "run-1", world["alice_id"], [])
    _add_check(world["db_path"], "run-2", world["alice_id"], ["search_empty"])
    _add_check(world["db_path"], "pitch-1", world["alice_id"], ["tool_failed", "search_empty"])

    queue = _queue(world, order="flagged")
    ids = [item["id"] for item in queue["items"]]
    flagged = {RUNNING, "t:pitch-1"}
    assert set(ids[:2]) == flagged
    assert queue["flagged"] == 2
    assert ids[:2] == [i for i in shuffled if i in flagged]          # each group in the usual shuffle
    assert ids[2:] == [i for i in shuffled if i not in flagged]
    by_id = {item["id"]: item for item in queue["items"]}
    assert by_id[RUNNING]["flags"] == ["search_empty"]               # the conversation carries its turns' flags
    assert by_id["t:pitch-1"]["flags"] == ["search_empty", "tool_failed"]
    assert by_id[SOLO]["flags"] == []
    assert _ids(world) == shuffled                                   # the plain shuffle is unchanged


def test_the_alerts_endpoint_reports_what_the_checks_found(world):
    with sqlite3.connect(world["db_path"]) as db:
        for n in range(3):
            db.execute("INSERT INTO turn_checks (trace_id, user_id, flags, stats, created_at) VALUES (?, ?, ?, ?, ?)",
                       (f"day-{n}", world["alice_id"], json.dumps(["search_empty"]),
                        json.dumps({"tool_calls": 2, "tool_failures": 0, "searches": 2, "searches_empty": 1}), _stamp(600)))
    body = world["client"].get("/health/alerts").json()
    assert body["status"] == "alerting"
    assert body["quality_window_hours"] == 24
    assert "search_empty" in [a["code"] for a in body["alerts"]]


def test_a_conversation_is_read_whole_in_turn_order(world):
    detail = _unit(world, RUNNING).json()
    assert [t["trace_id"] for t in detail["turns"]] == ["run-1", "run-2", "run-3"]
    assert detail["turns"][1]["response"] == "answer run-2"
    assert detail["turns"][2]["trace"]["error"] == "timeout"
    assert (detail["kind"], detail["source"], detail["review"]) == ("conversation", "chat", None)
    pitch = _unit(world, "t:pitch-1").json()
    assert (pitch["kind"], [t["trace_id"] for t in pitch["turns"]]) == ("turn", ["pitch-1"])


def test_save_a_failed_conversation_with_the_turn_that_went_wrong(world):
    saved = _save(world, RUNNING, passed=False, note="Lost the plan on the last turn.",
                  failure_modes=["Forgot Earlier  Turn", "forgot earlier turn", "Timed out"],
                  first_bad_trace_id="run-3")
    assert saved.status_code == 200, saved.text
    review = saved.json()["review"]
    assert review["failure_modes"] == ["forgot earlier turn", "timed out"]
    assert review["first_bad_trace_id"] == "run-3"

    assert RUNNING not in _ids(world)
    assert _ids(world, show="failed") == [RUNNING]
    assert _ids(world, show="all", mode="Timed Out") == [RUNNING]
    assert _unit(world, RUNNING).json()["review"]["note"] == "Lost the plan on the last turn."

    # Saving again replaces it. A pass has no failure modes and no turn that went wrong.
    assert _save(world, RUNNING, passed=True, note="Fine on a second read.", first_bad_trace_id="run-3").status_code == 200
    again = _unit(world, RUNNING).json()["review"]
    assert (again["passed"], again["failure_modes"], again["first_bad_trace_id"]) == (True, [], None)


def test_the_turn_that_went_wrong_must_belong_to_the_conversation(world):
    assert _save(world, RUNNING, passed=False, first_bad_trace_id="solo-1").status_code == 422
    assert _save(world, RUNNING, passed=False, first_bad_trace_id="mal-1").status_code == 422


def test_a_passing_conversation_cannot_carry_failure_modes(world):
    assert _save(world, SOLO, passed=True, failure_modes=["wrong tool"]).status_code == 422


def test_an_empty_review_removes_it(world):
    assert _save(world, SOLO, note="look again later").json()["review"]["passed"] is None
    assert _queue(world, show="reviewed")["total"] == 1
    assert _save(world, SOLO).json() == {"review": None}
    assert _queue(world, show="reviewed")["total"] == 0


def test_summary_counts_conversations_not_turns_and_rename_covers_both_kinds(world):
    _save(world, SOLO, passed=True)
    _save(world, RUNNING, passed=False, failure_modes=["wrong tool"])
    _save(world, "t:pitch-1", passed=False, failure_modes=["bad tool choice", "timed out"])
    summary = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()
    assert (summary["reviewed"], summary["passed"], summary["failed"]) == (3, 1, 2)
    assert {"source": "chat", "traces": 2, "reviewed": 2} in summary["sources"]       # two chats, four turns
    assert {"source": "recipes", "traces": 2, "reviewed": 1} in summary["sources"]

    renamed = world["client"].post(f"{REVIEW}/modes/rename", json={"old": "Wrong Tool", "new": "bad tool choice"},
                                   headers=world["alice"])
    assert renamed.json() == {"old": "wrong tool", "new": "bad tool choice", "changed": 1}
    modes = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()["modes"]
    assert [(m["mode"], m["count"]) for m in modes] == [("bad tool choice", 2), ("timed out", 1)]


def test_reviews_made_turn_by_turn_become_one_conversation_review(world):
    _add_turn_review(world["db_path"], "run-1", world["alice_id"], True, "fine", [])
    _add_turn_review(world["db_path"], "run-2", world["alice_id"], False, "searched the wrong thing", ["wrong tool"])
    _add_turn_review(world["db_path"], "run-3", world["alice_id"], False, "then timed out", ["timed out"])
    _add_turn_review(world["db_path"], "pitch-1", world["alice_id"], False, "bland", ["boring pitch"])

    review = _unit(world, RUNNING).json()["review"]
    assert review["passed"] is False
    assert review["first_bad_trace_id"] == "run-2"                      # the earliest failed turn
    assert review["failure_modes"] == ["wrong tool", "timed out"]
    assert review["note"] == "fine\n\nsearched the wrong thing\n\nthen timed out"
    # A one-shot turn keeps its own review, and nothing is counted twice.
    assert _unit(world, "t:pitch-1").json()["review"]["failure_modes"] == ["boring pitch"]
    summary = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()
    assert (summary["reviewed"], summary["failed"]) == (2, 2)
    with sqlite3.connect(world["db_path"]) as db:
        assert db.execute("SELECT trace_id FROM trace_reviews").fetchall() == [("pitch-1",)]


def test_another_admin_sees_and_changes_nothing_of_mine(world):
    _save(world, RUNNING, passed=False, failure_modes=["wrong tool"])

    # Mallory has a turn in a conversation with the same id; she sees only her own turn of it.
    assert _ids(world, "mallory", show="all") == [RUNNING]
    hers = _unit(world, RUNNING, "mallory").json()
    assert [t["trace_id"] for t in hers["turns"]] == ["mal-1"]
    assert hers["review"] is None
    assert _unit(world, SOLO, "mallory").status_code == 404
    assert _unit(world, "t:pitch-1", "mallory").status_code == 404
    assert _save(world, "t:pitch-1", "mallory", passed=True).status_code == 404
    assert world["client"].get(f"{REVIEW}/summary", headers=world["mallory"]).json()["reviewed"] == 0
    renamed = world["client"].post(f"{REVIEW}/modes/rename", json={"old": "wrong tool", "new": "x"},
                                   headers=world["mallory"])
    assert renamed.json()["changed"] == 0
    # Her own review of her own turn does not touch mine.
    assert _save(world, RUNNING, "mallory", passed=True).status_code == 200
    mine = _unit(world, RUNNING).json()["review"]
    assert (mine["passed"], mine["failure_modes"]) == (False, ["wrong tool"])


def test_bad_unit_ids_and_ordinary_users_are_refused(world):
    for bad in ("nope", "c:chat:", "c:recipes:recipes", "t:", "c:chat:no-such-conversation"):
        assert _unit(world, bad).status_code == 404, bad
    assert world["client"].get(f"{REVIEW}/queue", headers=world["bob"]).status_code == 403
    assert world["client"].get(f"{REVIEW}/summary", headers=world["bob"]).status_code == 403
    assert _save(world, SOLO, "bob", passed=True).status_code == 403
    assert world["client"].get(f"{REVIEW}/queue").status_code in (401, 403)


def test_a_chat_shows_turns_from_before_tracing_as_text_only(world):
    """A stored chat with three turns of messages, of which only the last two were traced."""
    db_path, alice_id = world["db_path"], world["alice_id"]
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO conversations (id, user_id, title, tags, topic_keywords, total_tokens_used, "
                   "context_window_size, custom_data, is_archived, created_at, updated_at) "
                   "VALUES ('conv-old', ?, 'Trip', '[]', '[]', 0, 20, '{}', 0, ?, ?)", (alice_id, _stamp(90), _stamp(70)))
        turns = [("early question", "early answer", 90), ("question old-2", "stored answer 2", 80),
                 ("question old-3", "stored answer 3", 70)]
        for n, (asked, answered, ago) in enumerate(turns):
            for role, content, offset in (("user", asked, 0), ("assistant", answered, -1)):
                db.execute("INSERT INTO messages (id, conversation_id, role, content, content_metadata, tool_calls, "
                           "token_count, created_at) VALUES (?, 'conv-old', ?, ?, '{}', '[]', 0, ?)",
                           (f"m{n}{role[0]}", role, content, _stamp(ago + offset)))
    _add_trace(db_path, "old-2", alice_id, conversation="conv-old", minutes_ago=80)
    _add_trace(db_path, "old-3", alice_id, conversation="conv-old", minutes_ago=70)

    detail = _unit(world, "c:chat:conv-old").json()
    assert [(t["user"], t["trace_id"]) for t in detail["turns"]] == [
        ("early question", None), ("question old-2", "old-2"), ("question old-3", "old-3")]
    assert detail["turns"][0]["trace"] is None
    assert detail["turns"][0]["response"] == "early answer"
    assert detail["turns"][1]["response"] == "stored answer 2"        # the stored message, not the trace's copy
    assert _save(world, "c:chat:conv-old", passed=False, first_bad_trace_id="old-3").status_code == 200


def test_two_requests_carrying_reviews_over_at_once_do_not_fail(world, monkeypatch):
    """The screen loads the queue and the summary together. If both start the carry-over, the
    second finds the conversation review already written and must not error or duplicate it."""
    from agent_system.adapters.inbound.api.routes import evals as evals_routes

    _add_turn_review(world["db_path"], "run-2", world["alice_id"], False, "searched the wrong thing", ["wrong tool"])
    assert _unit(world, RUNNING).json()["review"]["failure_modes"] == ["wrong tool"]       # first request wins
    _add_turn_review(world["db_path"], "run-3", world["alice_id"], False, "a late straggler", ["timed out"])

    async def stale_read(session, user_id):     # the second request read before the first one committed
        return set()

    monkeypatch.setattr(evals_routes, "_reviewed_conversations", stale_read)
    summary = world["client"].get(f"{REVIEW}/summary", headers=world["alice"])
    assert summary.status_code == 200, summary.text
    assert (summary.json()["reviewed"], summary.json()["failed"]) == (1, 1)                # counted once
    assert _queue(world, show="all")["total"] == 5
    assert _unit(world, RUNNING).json()["review"]["failure_modes"] == ["wrong tool"]       # the saved review stands


def test_a_partly_read_conversation_comes_over_as_note_only(world):
    """Two of the three turns were reviewed and passed. The third was never read, so the
    conversation is not passed: it carries the notes and waits for a verdict."""
    _add_turn_review(world["db_path"], "run-1", world["alice_id"], True, "fine", [])
    _add_turn_review(world["db_path"], "run-2", world["alice_id"], True, "", [])
    _add_turn_review(world["db_path"], "solo-1", world["alice_id"], True, "good map", [])

    partial = _unit(world, RUNNING).json()["review"]
    assert partial["passed"] is None
    assert "2 of 3 turns" in partial["note"]
    assert partial["note"].endswith("fine")
    assert _unit(world, SOLO).json()["review"]["passed"] is True          # its only turn was read
    summary = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()
    assert (summary["reviewed"], summary["passed"], summary["undecided"]) == (2, 1, 1)


def test_the_queue_reaches_older_conversations_only_when_asked(world):
    _add_trace(world["db_path"], "old-chat-1", world["alice_id"], conversation="conv-september",
               minutes_ago=45 * 24 * 60)
    older = "c:chat:conv-september"
    assert older not in _ids(world, show="all")                       # the default window is 30 days
    assert older in _ids(world, show="all", since_days=90)
    assert _unit(world, older).status_code == 200                     # it can be opened and reviewed either way
    assert _save(world, older, passed=True).status_code == 200


# -- code checks beside the reader's labels, and a draft case from a failed conversation ------


def _add_search_trace(db_path, trace_id: str, user_id: str, conversation: str, asked: str, query: str,
                      minutes_ago: int = 5) -> None:
    trace = {"user_input": asked, "response": "Here you go.", "error": None, "path": ["ChatLoop"],
             "tool_calls": [{"tool": "web_search", "arguments": {"query": query}, "result": "a page", "success": True}]}
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO turn_traces (id, user_id, conversation_id, source, user_input, path, trace, total_ms, "
            "input_tokens, output_tokens, cost_usd, created_at) VALUES (?, ?, ?, 'chat', ?, ?, ?, 900, 10, 5, 0.01, ?)",
            (trace_id, user_id, conversation, asked, '["ChatLoop"]', json.dumps(trace), _stamp(minutes_ago)))


@pytest.fixture
def searches(world):
    """Three chats of Alice's that searched the web: one typed the answer into the query, one
    used a street number nobody gave it, one searched cleanly."""
    db, alice = world["db_path"], world["alice_id"]
    _add_search_trace(db, "apple-0", alice, "conv-apple", "I love apples", "apples", minutes_ago=9)
    _add_search_trace(db, "apple-1", alice, "conv-apple", "How many calories in a small apple?",
                      "USDA small raw apple 149 g 77 calories", minutes_ago=8)
    _add_search_trace(db, "coffee-1", alice, "conv-coffee", "Where is Anvil coffee?",
                      "Anvil coffee 1018 Larch", minutes_ago=7)
    _add_search_trace(db, "weather-1", alice, "conv-weather", "What's the weather today?", "Springfield weather today",
                      minutes_ago=6)
    return world


def test_a_conversation_shows_what_the_search_check_saw(searches):
    detail = _unit(searches, "c:chat:conv-apple").json()
    assert detail["checks"] == [{"check": "search_grounding", "turn": 1,
                                 "query": "USDA small raw apple 149 g 77 calories",
                                 "numbers": ["149", "77"], "names": ["USDA"], "failed": True}]
    assert _unit(searches, "c:chat:conv-weather").json()["checks"][0]["failed"] is False   # "Springfield": a suspect name
    flags = {item["id"]: item["auto_flags"] for item in _queue(searches, show="all")["items"]}
    assert (flags["c:chat:conv-apple"], flags["c:chat:conv-coffee"], flags["c:chat:conv-weather"]) == (1, 1, 0)
    assert flags[RUNNING] == 0


def test_the_check_is_scored_against_the_readers_own_labels(searches):
    mode = "search_query_includes_llm_answer"
    _save(searches, "c:chat:conv-apple", passed=False, failure_modes=[mode], first_bad_trace_id="apple-1")
    _save(searches, "c:chat:conv-coffee", passed=True)                    # flagged by the check, passed by the reader
    _save(searches, "c:chat:conv-weather", passed=True)
    _save(searches, SOLO, passed=True)                                    # it searched too, cleanly
    _save(searches, JOURNAL, passed=True)                                 # no search in it: not counted
    out = searches["client"].get(f"{REVIEW}/checks", params={"mode": mode}, headers=searches["alice"]).json()
    assert {k: out[k] for k in ("units_with_a_search", "labelled", "caught", "missed", "false_alarms", "correctly_clean")} == {
        "units_with_a_search": 4, "labelled": 1, "caught": 1, "missed": 0, "false_alarms": 1, "correctly_clean": 2}
    assert {(u["id"], u["flagged"], u["labelled"]) for u in out["units"]} == {
        ("c:chat:conv-apple", True, True), ("c:chat:conv-coffee", True, False)}
    assert "same conversations" in out["note"]
    # another admin's labels are their own
    theirs = searches["client"].get(f"{REVIEW}/checks", params={"mode": mode}, headers=searches["mallory"]).json()
    assert theirs["units_with_a_search"] == 0


def test_a_failed_conversation_becomes_a_draft_case_up_to_the_turn_that_went_wrong(searches):
    import yaml

    _save(searches, "c:chat:conv-apple", passed=False, note="77 calories was in the query.",
          failure_modes=["search_query_includes_llm_answer"], first_bad_trace_id="apple-1")
    draft = searches["client"].get(f"{REVIEW}/unit/case", params={"id": "c:chat:conv-apple"},
                                   headers=searches["alice"]).json()
    assert (draft["turns_kept"], draft["turns_total"]) == (2, 2)
    case = yaml.safe_load(draft["yaml"])[0]
    assert case == draft["case"]
    assert case["turns"] == ["I love apples", "How many calories in a small apple?"]
    assert case["id"] == "how_many_calories_in_a_small_apple"
    assert case["tags"] == ["search_query_includes_llm_answer"]
    assert case["expect"] == {"tool": ["web_search"], "search_grounded": True}
    assert case["engines"] == ["loop"]
    assert draft["yaml"].startswith("# TODO:")
    assert "public" in draft["warning"]
    assert any("web_fixture" in line for line in draft["todo"])

    _save(searches, RUNNING, passed=False, first_bad_trace_id="run-2")    # stops at the second of three turns
    short = searches["client"].get(f"{REVIEW}/unit/case", params={"id": RUNNING}, headers=searches["alice"]).json()
    assert short["case"]["turns"] == ["question run-1", "question run-2"]
    assert "engines" not in short["case"]
    assert searches["client"].get(f"{REVIEW}/unit/case", params={"id": "c:chat:conv-apple"},
                                  headers=searches["mallory"]).status_code == 404


# -- tags, per-criterion verdicts, the drill-down, the split by length, the rubrics -----------


def _rows(world, table: str) -> int:
    with sqlite3.connect(world["db_path"]) as db:
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608 - a fixed table name


def test_a_passing_conversation_keeps_a_tag_and_a_failed_criterion(world):
    r = _save(world, RUNNING, passed=True, note="right answer, clumsy search", tags=["needed_correction", "not_the_model"],
              criteria={"bad_search_query": "fail", "map_shows_too_little": "pass", "made_up": "fail"})
    assert r.status_code == 200, r.text
    review = r.json()["review"]
    assert review["tags"] == ["needed_correction"]            # the tag for a failure does not fit a pass
    assert review["criteria"] == {"bad_search_query": "fail", "map_shows_too_little": "pass"}
    assert review["failure_modes"] == []
    assert review["diagnosis"] is None
    assert _unit(world, RUNNING).json()["review"]["criteria"]["bad_search_query"] == "fail"
    by_id = {item["id"]: item for item in _queue(world, show="all")["items"]}
    assert by_id[RUNNING]["review"]["tags"] == ["needed_correction"]


def test_a_failed_criterion_on_a_failed_conversation_gets_its_chip_and_a_chip_means_fail(world):
    review = _save(world, SOLO, passed=False, failure_modes=["map_shows_too_little"],
                   criteria={"bad_search_query": "fail", "map_shows_too_little": "pass"}).json()["review"]
    assert review["failure_modes"] == ["map_shows_too_little", "bad_search_query"]
    assert review["criteria"] == {"bad_search_query": "fail", "map_shows_too_little": "fail"}


def test_a_save_from_a_list_view_leaves_tags_criteria_and_the_drill_down_alone(world):
    _save(world, RUNNING, passed=False, note="lost the thread", tags=["not_the_model"], criteria={"map_shows_too_little": "pass"},
          diagnosis={"cannot_tell": True, "kind": "anchoring"})
    review = _save(world, RUNNING, passed=False, note="lost the thread, edited").json()["review"]   # no new fields sent
    assert review["tags"] == ["not_the_model"]
    assert review["criteria"] == {"map_shows_too_little": "pass"}
    assert review["diagnosis"] == {"cannot_tell": True, "kind": "anchoring", "decided_by": "reading"}


def test_the_drill_down_follows_the_verdict_and_the_marked_turn(world):
    saved = _save(world, RUNNING, passed=False, diagnosis={"cannot_tell": True, "kind": "truncation", "decided_by": "replay"})
    assert saved.json()["review"]["diagnosis"] == {"cannot_tell": True, "kind": "truncation", "decided_by": "replay"}
    marked = _save(world, RUNNING, passed=False, first_bad_trace_id="run-2", diagnosis={"cannot_tell": True, "kind": "truncation"})
    assert marked.json()["review"]["diagnosis"]["cannot_tell"] is False      # a marked turn wins over "cannot tell"
    assert marked.json()["review"]["first_bad_trace_id"] == "run-2"
    assert _save(world, RUNNING, passed=False, diagnosis={"kind": "made up"}).status_code == 422
    # a one-turn conversation has nothing to drill into
    assert _save(world, SOLO, passed=False, diagnosis={"cannot_tell": True, "kind": "anchoring"}).json()["review"]["diagnosis"] is None
    # and a conversation that now passes loses its drill-down
    assert _save(world, RUNNING, passed=True).json()["review"]["diagnosis"] is None
    assert _rows(world, "review_diagnoses") == 0


def test_removing_a_review_removes_what_hangs_off_it(world):
    _save(world, RUNNING, passed=False, tags=["not_the_model"], criteria={"bad_search_query": "fail"},
          diagnosis={"cannot_tell": True})
    assert (_rows(world, "review_marks"), _rows(world, "review_diagnoses")) == (1, 1)
    assert _save(world, RUNNING, passed=None, note="", failure_modes=[], tags=[], criteria={}).json() == {"review": None}
    assert (_rows(world, "review_marks"), _rows(world, "review_diagnoses"), _rows(world, "conversation_reviews")) == (0, 0, 0)


def test_one_admin_never_sees_anothers_tags_on_a_conversation_with_the_same_id(world):
    _save(world, RUNNING, passed=True, tags=["needed_correction"], criteria={"bad_search_query": "fail"})
    assert _unit(world, RUNNING, "mallory").json()["review"] is None
    mallory = _save(world, RUNNING, "mallory", passed=True).json()["review"]
    assert (mallory["tags"], mallory["criteria"]) == ([], {})


def test_the_summary_splits_by_length_and_reports_criteria_tags_and_diagnosis(world):
    _save(world, RUNNING, passed=False, failure_modes=["bad_search_query"], tags=["not_the_model"],
          first_bad_trace_id="run-2", diagnosis={"kind": "anchoring"})
    _save(world, SOLO, passed=True, tags=["needed_correction"], criteria={"bad_search_query": "fail", "map_shows_too_little": "pass"})
    _save(world, JOURNAL, passed=True)
    summary = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()
    rows = {row["turns"]: row for row in summary["by_length"]}
    assert (rows["1"]["reviewed"], rows["1"]["passed"]) == (2, 2)
    assert (rows["2-4"]["reviewed"], rows["2-4"]["failed"], rows["2-4"]["too_few"]) == (1, 1, True)
    assert summary["tags"] == {"needed_correction": 1, "not_the_model": 1}
    criteria = {row["criterion"]: row for row in summary["criteria"]}
    assert criteria["bad_search_query"] == {"criterion": "bad_search_query", "checked": 2, "passed": 0, "failed": 2,
                                            "failed_on_passing": 1}
    assert criteria["map_shows_too_little"]["passed"] == 1
    assert summary["drilldown"] == {"failed_multi_turn": 1, "first_bad_marked": 1, "cannot_tell": 0, "missing_first_bad": 0,
                                    "missing_kind": 0, "kinds": {"anchoring": 1}}


def test_renaming_a_failure_mode_away_takes_the_failed_criterion_with_it(world):
    _save(world, RUNNING, passed=False, criteria={"bad_search_query": "fail"})
    r = world["client"].post(f"{REVIEW}/modes/rename", json={"old": "bad_search_query", "new": "search went wrong"},
                             headers=world["alice"])
    assert r.status_code == 200, r.text
    review = _unit(world, RUNNING).json()["review"]
    assert review["failure_modes"] == ["search went wrong"]
    assert review["criteria"] == {}


def test_the_rubrics_are_served_to_admins_only(world):
    r = world["client"].get(f"{REVIEW}/rubrics", headers=world["alice"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert [c["name"] for c in body["criteria"]][:1] == ["bad_search_query"]
    assert body["session"]["question"].endswith("?")
    assert "anchoring" in body["failure_kinds"]
    assert [t["name"] for t in body["tags"]] == ["needed_correction", "not_the_model"]
    assert world["client"].get(f"{REVIEW}/rubrics", headers=world["bob"]).status_code == 403


def test_a_turn_says_how_much_history_the_model_could_not_see(world):
    with sqlite3.connect(world["db_path"]) as db:
        trace = json.loads(db.execute("SELECT trace FROM turn_traces WHERE id = 'run-3'").fetchone()[0])
        trace["history"] = {"shown": 4, "omitted": 6, "clipped": 0}
        db.execute("UPDATE turn_traces SET trace = ? WHERE id = 'run-3'", (json.dumps(trace),))
    turns = _unit(world, RUNNING).json()["turns"]
    assert turns[2]["trace"]["history"] == {"shown": 4, "omitted": 6, "clipped": 0}
    assert turns[0]["trace"].get("history") is None


def test_flipping_a_pass_to_a_fail_from_a_list_view_keeps_the_failed_criterion(world):
    """The label a judge will be tuned on must survive a save that knows nothing of criteria."""
    _save(world, RUNNING, passed=True, criteria={"bad_search_query": "fail", "answered_without_lookup": "pass"})
    review = _save(world, RUNNING, passed=False, note="on reflection it did not help").json()["review"]
    assert review["criteria"] == {"bad_search_query": "fail", "answered_without_lookup": "pass"}
    assert review["failure_modes"] == ["bad_search_query"]
    # once failed, a chip removed from a list view does take its verdict with it
    review = _save(world, RUNNING, passed=False, note="on reflection it did not help").json()["review"]
    assert review["failure_modes"] == []
    assert review["criteria"] == {"answered_without_lookup": "pass"}


def test_a_note_with_no_verdict_keeps_a_failed_criterion_without_a_chip(world):
    review = _save(world, RUNNING, note="not sure yet", criteria={"bad_search_query": "fail"}).json()["review"]
    assert review["passed"] is None
    assert review["criteria"] == {"bad_search_query": "fail"}
    assert review["failure_modes"] == []
    review = _save(world, RUNNING, passed=False, note="it failed").json()["review"]   # a list view gives the verdict
    assert review["failure_modes"] == ["bad_search_query"]


def test_an_unknown_tag_is_refused(world):
    assert _save(world, RUNNING, passed=True, tags=["needed_a_nap"]).status_code == 422
