"""End-to-end API tests: the basic conversation, chat and plan routes, used as a signed-in user.

Every /api/v1 route except sign-in needs a bearer token, so the client below bootstraps the first
account and sends its token. The chat turn is stubbed: these tests are about the routes, not the
model, and must not call OpenAI.
"""

import pytest
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.adapters.outbound import fsm, llm
from agent_system.adapters.outbound.fsm import WorkflowResult
from agent_system.composition_root.config import Settings, get_settings

pytestmark = pytest.mark.e2e

API = "/api/v1"


@pytest.fixture
def anon(tmp_path, monkeypatch):
    """A client with no sign-in, on a fresh database."""
    monkeypatch.setenv("SECRET_KEY", "k" * 48)
    get_settings.cache_clear()
    settings = Settings(
        openai_api_key="test-key",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
        debug=True,
    )
    with TestClient(create_app(settings)) as client:
        yield client
    get_settings.cache_clear()


@pytest.fixture
def client(anon):
    """The same client, signed in as the bootstrapped first user."""
    boot = anon.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": "correct-horse-battery"})
    assert boot.status_code in (200, 201), boot.text
    anon.headers["Authorization"] = f"Bearer {boot.json()['access_token']}"
    return anon


class TestHealthEndpoint:
    def test_health_check(self, anon):
        response = anon.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"


class TestRootEndpoint:
    def test_root_returns_api_info(self, anon):
        response = anon.get("/")
        assert response.status_code == 200
        data = response.json()
        assert "name" in data
        assert "version" in data


class TestSignInRequired:
    @pytest.mark.parametrize(("method", "path"), [
        ("get", "/conversations"), ("post", "/conversations"), ("post", "/agent/chat"),
        ("get", "/plans"), ("post", "/plans"),
    ])
    def test_api_routes_refuse_an_anonymous_caller(self, anon, method, path):
        assert getattr(anon, method)(f"{API}{path}").status_code == 401


class TestConversationEndpoints:
    def test_create_conversation(self, client):
        response = client.post(f"{API}/conversations", json={"title": "Test Conversation"})
        assert response.status_code == 201
        data = response.json()
        assert data["title"] == "Test Conversation"
        assert "id" in data

    def test_list_conversations(self, client):
        created = client.post(f"{API}/conversations", json={"title": "Test"}).json()

        response = client.get(f"{API}/conversations")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert created["id"] in [c["id"] for c in data]


class TestAgentEndpoints:
    def test_chat_creates_response(self, client, monkeypatch):
        seen: list[str] = []

        async def turn(user_input, state, deps):
            seen.append(user_input)
            return WorkflowResult(response="I'm well, thanks.", suggestions=[])

        async def title(message, api_key=None):
            return "Greeting"

        monkeypatch.setattr(fsm, "run_agent_workflow", turn)
        monkeypatch.setattr(llm, "generate_conversation_title", title)

        response = client.post(f"{API}/agent/chat", json={"message": "Hello, how are you?"})
        assert response.status_code == 200
        data = response.json()
        assert data["response"] == "I'm well, thanks."
        assert "conversation_id" in data
        assert data["suggestions"] == []
        assert seen == ["Hello, how are you?"]

        conversation = client.get(f"{API}/conversations/{data['conversation_id']}").json()
        assert conversation["title"] == "Greeting"


class TestPlanEndpoints:
    def test_create_plan(self, client):
        response = client.post(
            f"{API}/plans",
            json={
                "goal_description": "Build a feature",
                "success_criteria": ["Feature works"],
                "steps": [{"description": "Design"}, {"description": "Implement"}],
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["goal_description"] == "Build a feature"
        assert len(data["steps"]) == 2

    def test_list_plans(self, client):
        response = client.get(f"{API}/plans")
        assert response.status_code == 200
        assert isinstance(response.json(), list)
