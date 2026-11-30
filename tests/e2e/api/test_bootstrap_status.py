"""The login page asks whether first-time setup is needed without creating anything.

No model or network call happens.
"""

import sqlite3

import pytest
from starlette.testclient import TestClient

from agent_system.adapters.inbound.api import create_app
from agent_system.composition_root.config import Settings, get_settings

API = "/api/v1"
PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _fresh_state(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "k" * 48)
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fresh(tmp_path):
    """An app on a database with no users, and the path to that database."""
    db_path = tmp_path / "bootstrap.db"
    settings = Settings(database_url=f"sqlite+aiosqlite:///{db_path}", debug=False)
    with TestClient(create_app(settings)) as client:
        yield client, db_path


def _row_counts(db_path) -> dict[str, int]:
    """Rows in every table, so a write anywhere shows up."""
    with sqlite3.connect(db_path) as db:
        tables = [name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {table: db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in tables}


@pytest.mark.e2e
def test_status_says_setup_is_needed_and_writes_nothing(fresh):
    client, db_path = fresh
    before = _row_counts(db_path)
    assert before["users"] == 0

    for _ in range(3):
        answer = client.get(f"{API}/auth/bootstrap/status")
        assert answer.status_code == 200, answer.text
        assert answer.json() == {"needed": True}

    assert _row_counts(db_path) == before
    # Setup is still open afterwards: asking did not use it up.
    boot = client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD})
    assert boot.status_code == 200, boot.text
    assert boot.json()["user"]["is_superuser"] is True


@pytest.mark.e2e
def test_status_says_no_setup_once_a_user_exists(fresh):
    client, db_path = fresh
    assert client.post(f"{API}/auth/bootstrap", json={"email": "alice@example.com", "password": PASSWORD}).status_code == 200
    before = _row_counts(db_path)
    assert before["users"] == 1

    answer = client.get(f"{API}/auth/bootstrap/status")
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"needed": False}

    assert _row_counts(db_path) == before
    # The status and the bootstrap route agree.
    again = client.post(f"{API}/auth/bootstrap", json={"email": "mallory@example.com", "password": PASSWORD})
    assert again.status_code == 400


@pytest.mark.e2e
def test_status_only_answers_get(fresh):
    client, db_path = fresh
    assert client.post(f"{API}/auth/bootstrap/status", json={"email": "a@example.com", "password": PASSWORD}).status_code == 405
    assert _row_counts(db_path)["users"] == 0
