"""Trace review API: the queue, saving and removing a review, the summary, renaming a failure
mode, and that one admin cannot read or review another's turns.

Traces are written straight into the database; no model or network call happens.
"""

import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.composition_root.config import Settings, get_settings

pytestmark = pytest.mark.e2e

API = "/api/v1"
PASSWORD = "correct-horse-battery"
REVIEW = f"{API}/evals/review"


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _add_trace(db_path, trace_id: str, user_id: str, *, source: str = "chat", minutes_ago: int = 5,
               error: str | None = None, tools: tuple[str, ...] = ()) -> None:
    trace = {"user_input": f"question {trace_id}", "response": f"answer {trace_id}", "error": error,
             "tool_calls": [{"tool": t, "arguments": {}, "result": "ok", "success": True} for t in tools]}
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO turn_traces (id, user_id, conversation_id, source, user_input, path, trace, total_ms, "
            "input_tokens, output_tokens, cost_usd, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (trace_id, user_id, "conv-1", source, trace["user_input"], "[]", json.dumps(trace), 1200.0, 10, 5, 0.01,
             (datetime.utcnow() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S.%f")),
        )


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two admins, Alice and Mallory, and an ordinary user, Bob. Alice has four traced turns."""
    monkeypatch.setenv("SECRET_KEY", "k" * 48)
    get_settings.cache_clear()
    db_path = tmp_path / "review.db"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{db_path}", debug=False)
    with TestClient(create_app(settings)) as client:
        boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD}).json()
        alice = boot["access_token"]
        ids = {}
        for name in ("mallory", "bob"):
            user = client.post(f"{API}/auth/register", json={"email": f"{name}@example.com", "password": PASSWORD},
                               headers=_bearer(alice)).json()
            ids[name] = user["id"]
        with sqlite3.connect(db_path) as db:
            db.execute("UPDATE users SET is_superuser = 1 WHERE id = ?", (ids["mallory"],))
        tokens = {name: client.post(f"{API}/auth/login", json={"email": f"{name}@example.com", "password": PASSWORD})
                  .json()["access_token"] for name in ids}
        _add_trace(db_path, "t-old", boot["user"]["id"], minutes_ago=40)
        _add_trace(db_path, "t-tools", boot["user"]["id"], minutes_ago=30, tools=("web_search", "show_map"))
        _add_trace(db_path, "t-error", boot["user"]["id"], minutes_ago=20, error="timeout", source="journal")
        _add_trace(db_path, "t-new", boot["user"]["id"], minutes_ago=10)
        _add_trace(db_path, "t-mallory", ids["mallory"], minutes_ago=5)
        yield {"client": client, "alice": _bearer(alice), "mallory": _bearer(tokens["mallory"]),
               "bob": _bearer(tokens["bob"]), "db_path": db_path}
    get_settings.cache_clear()


def _queue(world, who: str = "alice", **params) -> dict:
    r = world["client"].get(f"{REVIEW}/queue", params=params, headers=world[who])
    assert r.status_code == 200, r.text
    return r.json()


def _save(world, trace_id: str, who: str = "alice", **body):
    return world["client"].put(f"{REVIEW}/traces/{trace_id}", json=body, headers=world[who])


def test_queue_lists_own_unreviewed_turns_with_error_and_tools(world):
    queue = _queue(world, order="recent")
    assert [item["id"] for item in queue["items"]] == ["t-new", "t-error", "t-tools", "t-old"]
    assert queue["total"] == 4
    by_id = {item["id"]: item for item in queue["items"]}
    assert by_id["t-error"]["error"] == "timeout"
    assert by_id["t-error"]["source"] == "journal"
    assert by_id["t-tools"]["tools"] == ["web_search", "show_map"]
    assert by_id["t-new"]["review"] is None
    assert [item["id"] for item in _queue(world, order="recent", source="journal")["items"]] == ["t-error"]


def test_random_order_is_the_same_on_every_request(world):
    first = [item["id"] for item in _queue(world)["items"]]
    assert first == [item["id"] for item in _queue(world)["items"]]
    assert sorted(first) == ["t-error", "t-new", "t-old", "t-tools"]


def test_save_review_then_it_leaves_the_unreviewed_queue(world):
    saved = _save(world, "t-tools", passed=False, note="Gave a street address nobody supplied.",
                  failure_modes=["Made-up  Address", "made-up address", "Wrong tool"])
    assert saved.status_code == 200, saved.text
    assert saved.json()["review"]["failure_modes"] == ["made-up address", "wrong tool"]

    assert "t-tools" not in [item["id"] for item in _queue(world)["items"]]
    assert [item["id"] for item in _queue(world, show="failed")["items"]] == ["t-tools"]
    assert [item["id"] for item in _queue(world, show="all", mode="Wrong Tool")["items"]] == ["t-tools"]

    detail = world["client"].get(f"{REVIEW}/traces/t-tools", headers=world["alice"]).json()
    assert detail["trace"]["response"] == "answer t-tools"
    assert detail["review"]["note"] == "Gave a street address nobody supplied."

    # Saving again replaces the review; there is one per trace and reader.
    assert _save(world, "t-tools", passed=True, note="On a second read this is fine.").status_code == 200
    again = world["client"].get(f"{REVIEW}/traces/t-tools", headers=world["alice"]).json()["review"]
    assert again["passed"] is True
    assert again["failure_modes"] == []


def test_a_passing_turn_cannot_carry_failure_modes(world):
    assert _save(world, "t-new", passed=True, failure_modes=["wrong tool"]).status_code == 422


def test_an_empty_review_removes_it(world):
    assert _save(world, "t-new", note="look again later").json()["review"]["passed"] is None
    assert _queue(world, show="reviewed")["total"] == 1
    assert _save(world, "t-new").json() == {"review": None}
    assert _queue(world, show="reviewed")["total"] == 0


def test_summary_and_rename(world):
    _save(world, "t-old", passed=True)
    _save(world, "t-tools", passed=False, failure_modes=["wrong tool"])
    _save(world, "t-error", passed=False, failure_modes=["bad tool choice", "timed out"])
    summary = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()
    assert (summary["reviewed"], summary["passed"], summary["failed"]) == (3, 1, 2)
    assert {m["mode"] for m in summary["modes"]} == {"wrong tool", "bad tool choice", "timed out"}
    assert {"source": "chat", "traces": 3, "reviewed": 2} in summary["sources"]

    renamed = world["client"].post(f"{REVIEW}/modes/rename", json={"old": "Wrong Tool", "new": "bad tool choice"},
                                   headers=world["alice"])
    assert renamed.json() == {"old": "wrong tool", "new": "bad tool choice", "changed": 1}
    modes = world["client"].get(f"{REVIEW}/summary", headers=world["alice"]).json()["modes"]
    assert [(m["mode"], m["count"]) for m in modes] == [("bad tool choice", 2), ("timed out", 1)]


def test_another_admin_sees_and_changes_nothing_of_mine(world):
    _save(world, "t-tools", passed=False, failure_modes=["wrong tool"])

    assert [item["id"] for item in _queue(world, "mallory", show="all")["items"]] == ["t-mallory"]
    assert world["client"].get(f"{REVIEW}/traces/t-tools", headers=world["mallory"]).status_code == 404
    assert _save(world, "t-tools", "mallory", passed=True).status_code == 404
    assert world["client"].get(f"{REVIEW}/summary", headers=world["mallory"]).json()["reviewed"] == 0
    renamed = world["client"].post(f"{REVIEW}/modes/rename", json={"old": "wrong tool", "new": "x"},
                                   headers=world["mallory"])
    assert renamed.json()["changed"] == 0
    mine = world["client"].get(f"{REVIEW}/traces/t-tools", headers=world["alice"]).json()["review"]
    assert mine["failure_modes"] == ["wrong tool"]


def test_ordinary_users_are_refused(world):
    assert world["client"].get(f"{REVIEW}/queue", headers=world["bob"]).status_code == 403
    assert world["client"].get(f"{REVIEW}/summary", headers=world["bob"]).status_code == 403
    assert _save(world, "t-new", "bob", passed=True).status_code == 403
    assert world["client"].get(f"{REVIEW}/queue").status_code in (401, 403)
