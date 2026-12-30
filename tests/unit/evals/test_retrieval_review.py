"""The local reading page: a ruling changes one line of the set's file and nothing else."""

import json
import threading
import urllib.error
import urllib.request

import pytest
import yaml

from agent_system.evals.retrieval_review import PAGE, apply_ruling, make_server, save_ruling, view
from agent_system.evals.retrieval_set import SETS_DIR, RetrievalSet

pytestmark = pytest.mark.unit

SET = """# a comment that must survive
name: tiny
users:
  ada:
    items:
      - {id: a1, text: "The kettle is the blue one, on the top shelf."}
      - {id: a2, text: "The teapot is the brown one on the bottom shelf."}
      - {id: a3, text: "The blue jug holds the wooden spoons."}
  bo:
    items:
      - {id: b1, crowds: a1, text: "My kettle is the green one on the top shelf."}
queries:
  # plain ones first
  - {id: q1, kind: plain, text: "Where are the spoons, then?", gold: [a3]}
  - {id: q2, kind: hard, text: "Which one do I boil water in?", gold: [a1], lookalikes: [a2, a3], note: "has a note"}
"""


def line(text: str, query_id: str) -> str:
    return next(row for row in text.split("\n") if f"id: {query_id}," in row)


def test_a_ruling_is_written_onto_the_questions_own_line():
    out = apply_ruling(SET, "q1", status="kept", realism=4)
    assert line(out, "q1") == '  - {id: q1, kind: plain, text: "Where are the spoons, then?", gold: [a3], status: kept, realism: 4}'
    assert out.replace(line(out, "q1"), line(SET, "q1")) == SET  # every other character is as it was
    assert RetrievalSet.model_validate(yaml.safe_load(out)).queries[0].status == "kept"


def test_a_ruling_replaces_the_one_before_it_and_keeps_a_note():
    once = apply_ruling(SET, "q2", status="dropped", realism=2)
    twice = apply_ruling(once, "q2", status="kept", realism=None)
    assert line(twice, "q2").endswith('lookalikes: [a2, a3], status: kept, note: "has a note"}')
    back = apply_ruling(twice, "q2", status="draft", realism=None)
    assert back == SET  # undoing leaves the file exactly as it started
    q2 = RetrievalSet.model_validate(yaml.safe_load(once)).queries[1]
    assert (q2.status, q2.realism, q2.note) == ("dropped", 2, "has a note")


def test_bad_rulings_and_unknown_questions_are_refused():
    with pytest.raises(ValueError, match="status must be"):
        apply_ruling(SET, "q1", status="maybe", realism=None)
    with pytest.raises(ValueError, match="1 to 5"):
        apply_ruling(SET, "q1", status="kept", realism=9)
    with pytest.raises(ValueError, match="found 0"):
        apply_ruling(SET, "q9", status="kept", realism=None)
    spread = SET.replace('gold: [a3]}', 'gold: [a3],\n     note: "wrapped"}')
    with pytest.raises(ValueError, match="not written on one line"):
        apply_ruling(spread, "q1", status="kept", realism=None)


def test_every_question_in_the_shipped_set_can_be_ruled_on():
    text = (SETS_DIR / "memory.yaml").read_text()
    rset = RetrievalSet.model_validate(yaml.safe_load(text))
    for q in rset.queries:
        text = apply_ruling(text, q.id, status="kept", realism=3)
    ruled = RetrievalSet.model_validate(yaml.safe_load(text))
    assert all(q.status == "kept" and q.realism == 3 for q in ruled.queries)
    assert [q.text for q in ruled.queries] == [q.text for q in rset.queries]


def test_saving_writes_the_file_and_the_view_shows_answers_and_the_other_users_item(tmp_path):
    path = tmp_path / "tiny.yaml"
    path.write_text(SET)
    shown = view(save_ruling(path, "q2", status="dropped", realism=1))
    assert "status: dropped, realism: 1" in path.read_text()
    assert list(tmp_path.iterdir()) == [path]  # no temporary file left behind
    q2 = shown["queries"][1]
    assert (q2["status"], q2["realism"]) == ("dropped", 1)
    assert q2["gold"] == [{"id": "a1", "text": "The kettle is the blue one, on the top shelf."}]
    assert [item["id"] for item in q2["lookalikes"]] == ["a2", "a3"]
    assert q2["other_user"] == ["My kettle is the green one on the top shelf."]
    assert shown["report"]["dropped"] == 1


def call(url: str, token: str | None, body: dict | None = None) -> tuple[int, str]:
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"X-Token": token} if token else {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - a local test server
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def test_the_page_is_served_locally_and_a_write_needs_the_token(tmp_path):
    path = tmp_path / "tiny.yaml"
    path.write_text(SET)
    server, url = make_server(path, port=0, token="secret")
    base = url.split("/?")[0]
    assert url.startswith("http://127.0.0.1:")
    assert server.server_address[0] == "127.0.0.1"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert call(base + "/", None)[0] == 403
        assert call(base + "/api/rule", None, {"id": "q1", "status": "kept"})[0] == 403
        assert path.read_text() == SET  # the refused write changed nothing

        status, page = call(url, None)  # the token in the address opens the page
        assert status == 200
        assert page == PAGE
        status, body = call(base + "/api/set", "secret")
        assert (status, len(json.loads(body)["queries"])) == (200, 2)

        status, body = call(base + "/api/rule", "secret", {"id": "q1", "status": "kept", "realism": 5})
        assert status == 200
        assert json.loads(body)["queries"][0]["status"] == "kept"
        assert "status: kept, realism: 5" in path.read_text()

        status, body = call(base + "/api/rule", "secret", {"id": "q1", "status": "nonsense"})
        assert status == 400
        assert "status must be" in json.loads(body)["error"]
    finally:
        server.shutdown()
        server.server_close()
