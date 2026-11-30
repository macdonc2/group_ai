"""The chat panel's stored trace: the newest turn of a conversation as steps, returned only to
the user whose turn it was.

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
LOOP_STEPS = [
    {"id": "m1", "kind": "model", "status": "ok", "n": 1, "decision": "tools", "tools": ["calculate"]},
    {"id": "call-1", "kind": "tool", "status": "ok", "tool": "calculate", "args": {"expression": "2+2"},
     "summary": "2+2 = 4"},
    {"id": "end", "kind": "end", "status": "ok", "stopped": "answered"},
]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _add_trace(db_path, trace_id: str, user_id: str, conversation: str, trace: dict, *, minutes_ago: int,
               source: str = "chat") -> None:
    at = (datetime.utcnow() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S.%f")
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO turn_traces (id, user_id, conversation_id, source, user_input, path, trace, total_ms, "
            "input_tokens, output_tokens, cost_usd, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (trace_id, user_id, conversation, source, "question", json.dumps(trace.get("path", [])), json.dumps(trace),
             1200.0, 10, 5, 0.01, at),
        )


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Alice (an admin) and Bob (an ordinary user), each with turns of their own."""
    monkeypatch.setenv("SECRET_KEY", "k" * 48)
    get_settings.cache_clear()
    db_path = tmp_path / "chat-trace.db"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{db_path}", debug=False)
    with TestClient(create_app(settings)) as client:
        boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD}).json()
        alice, alice_id = boot["access_token"], boot["user"]["id"]
        bob_id = client.post(f"{API}/auth/register", json={"email": "bob@example.com", "password": PASSWORD},
                             headers=_bearer(alice)).json()["id"]
        bob = client.post(f"{API}/auth/login", json={"email": "bob@example.com", "password": PASSWORD}).json()["access_token"]
        loop = {"path": ["ChatLoop", "FinalizeKnowledge"], "total_ms": 3100.0, "steps": LOOP_STEPS,
                "usage": {"cost_usd": 0.03, "input_tokens": 700, "output_tokens": 90, "llm_calls": 2}}
        _add_trace(db_path, "old", bob_id, "conv-bob", {"path": ["ChatLoop"], "steps": LOOP_STEPS[:1]}, minutes_ago=30)
        _add_trace(db_path, "new", bob_id, "conv-bob", loop, minutes_ago=5)
        _add_trace(db_path, "fsm", alice_id, "conv-alice", {"path": ["ReceiveInput", "GenerateResponse"],
                                                            "tool_calls": [{"tool": "web_search"}]}, minutes_ago=5)
        _add_trace(db_path, "journal", bob_id, "conv-journal", loop, minutes_ago=5, source="journal")
        yield {"client": client, "alice": _bearer(alice), "bob": _bearer(bob)}
    get_settings.cache_clear()


def _get(world, who: str, conversation: str):
    return world["client"].get(f"{API}/conversations/{conversation}/trace", headers=world[who])


def test_owner_gets_the_newest_turn_as_steps_with_totals(world):
    r = _get(world, "bob", "conv-bob")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["engine"] == "loop"
    assert body["steps"] == LOOP_STEPS  # the newest turn, not the older one
    assert body["summary"]["cost_usd"] == 0.03
    assert body["summary"]["total_ms"] == 3100.0
    assert not {"tool_calls", "llm_calls", "trace"} & set(body)  # steps only, never the raw trace


def test_another_user_cannot_read_it_even_as_an_admin(world):
    assert _get(world, "alice", "conv-bob").status_code == 404
    assert _get(world, "bob", "conv-alice").status_code == 404
    assert _get(world, "bob", "no-such-conversation").status_code == 404


def test_it_needs_a_login(world):
    assert world["client"].get(f"{API}/conversations/conv-bob/trace").status_code in (401, 403)


def test_state_machine_turn_reports_its_engine_and_no_steps(world):
    body = _get(world, "alice", "conv-alice").json()
    assert (body["engine"], body["steps"]) == ("fsm", [])


def test_only_chat_turns_are_served(world):
    assert _get(world, "bob", "conv-journal").status_code == 404
