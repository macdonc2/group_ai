"""The chat stream takes its message in the request body, so a long one (a pasted document) is
not cut off by the length limit of a web address.

The turn itself is replaced by a stub: these tests are about how the message and the sign-in
reach it, not about the model.
"""

import json

import pytest
from starlette.responses import StreamingResponse
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.adapters.inbound.api.routes import agent as agent_routes
from agent_system.composition_root.config import Settings, get_settings

pytestmark = pytest.mark.e2e

API = "/api/v1"
PASSWORD = "correct-horse-battery"
LONG = "A line from a pasted document. " * 2000          # about 62,000 characters


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "k" * 48)
    get_settings.cache_clear()
    seen: list[dict] = []

    async def stub(**kwargs):
        seen.append(kwargs)

        async def events():
            yield "data: " + json.dumps({"event_type": "response", "message": "ok"}) + "\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    monkeypatch.setattr(agent_routes, "_stream_chat", stub)
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'stream.db'}", debug=False)
    with TestClient(create_app(settings)) as client:
        boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD}).json()
        yield {"client": client, "token": boot["access_token"], "user_id": boot["user"]["id"], "seen": seen}
    get_settings.cache_clear()


def test_a_long_message_arrives_whole_in_the_body(world):
    reply = world["client"].post(
        f"{API}/agent/chat/stream", headers={"Authorization": f"Bearer {world['token']}"},
        json={"message": LONG, "conversation_id": "c-1", "persona": "macho_man", "engine": "loop"})

    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("text/event-stream")
    assert '"event_type": "response"' in reply.text
    turn = world["seen"][0]
    assert turn["message"] == LONG
    assert (turn["conversation_id"], turn["persona"], turn["engine"]) == ("c-1", "macho_man", "loop")
    assert turn["current_user_id"] == world["user_id"]


def test_the_body_route_needs_a_sign_in_and_a_message(world):
    client = world["client"]
    assert client.post(f"{API}/agent/chat/stream", json={"message": "hi"}).status_code == 401
    # A token in the address is not accepted here: that is what this route exists to avoid.
    assert client.post(f"{API}/agent/chat/stream", params={"token": world["token"]},
                       json={"message": "hi"}).status_code == 401
    assert client.post(f"{API}/agent/chat/stream", headers={"Authorization": f"Bearer {world['token']}"},
                       json={"message": ""}).status_code == 422
    assert world["seen"] == []


def test_the_address_form_still_works_for_a_page_loaded_before_the_change(world):
    reply = world["client"].get(f"{API}/agent/chat/stream", params={"message": "hi", "token": world["token"]})

    assert reply.status_code == 200
    assert world["seen"][0]["message"] == "hi"
    assert world["seen"][0]["current_user_id"] == world["user_id"]
    assert world["client"].get(f"{API}/agent/chat/stream", params={"message": "hi"}).status_code == 401
