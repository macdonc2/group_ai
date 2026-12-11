"""Error analysis after the first read: the notes as rows, failure modes with definitions,
marking a mode on many reviews at once, and grouping notes by similarity.

Traces are written straight into the database and the embedding model is a fake, so nothing
here calls a model or the network.
"""

import pytest

from agent_system.domain.ports.embedding import EmbeddingResult

from .test_trace_review_api import (  # noqa: F401
    JOURNAL,
    REVIEW,
    RUNNING,
    SOLO,
    _queue,
    _save,
    world,
)

pytestmark = pytest.mark.e2e

PITCH_1, PITCH_2 = "t:pitch-1", "t:pitch-2"


class FakeEmbedder:
    """Puts a note on one of three axes by a keyword, and counts what it was asked to embed."""

    AXES = {"filter": 0, "tone": 1, "pool": 2}

    def __init__(self, model: str = "fake-embed") -> None:
        self.model, self.calls = model, []

    async def embed_batch(self, texts):
        self.calls.append(list(texts))
        out = []
        for text in texts:
            v = [0.0, 0.0, 0.0, 0.01 * (len(text) % 7)]
            v[next((axis for word, axis in self.AXES.items() if word in text), 0)] = 1.0
            out.append(EmbeddingResult(text=text, embedding=v, model=self.model, dimensions=4, tokens_used=1))
        return out

    async def embed(self, text):
        return (await self.embed_batch([text]))[0]

    def get_dimensions(self):
        return 4


def _get(world, path, who="alice", **params):  # noqa: F811
    return world["client"].get(f"{REVIEW}/{path}", params=params, headers=world[who])


def _post(world, path, who="alice", **body):  # noqa: F811
    return world["client"].post(f"{REVIEW}/{path}", json=body, headers=world[who])


def _notes(world, who="alice"):  # noqa: F811
    r = _get(world, "notes", who)
    assert r.status_code == 200, r.text
    return r.json()


def _five_notes(world):  # noqa: F811
    _save(world, RUNNING, passed=False, note="dropped the pet filter from the search")
    _save(world, SOLO, passed=False, note="lost the price filter on the follow-up")
    _save(world, JOURNAL, passed=False, note="tone too casual for a hard day")
    _save(world, PITCH_1, passed=False, note="tone reads like an advert")
    _save(world, PITCH_2, passed=False, note="said the place has a pool, it does not")


def test_a_queue_row_can_be_read_without_opening_it(world):  # noqa: F811
    by_id = {item["id"]: item for item in _queue(world, show="all", order="recent")["items"]}
    assert by_id[SOLO]["steps"] == [{"tool": "show_map", "ok": True}, {"tool": "web_search", "ok": True}]
    assert by_id[RUNNING]["answer"] == "answer run-3"          # what was finally said
    assert by_id[JOURNAL]["steps"] == []


def test_notes_are_listed_oldest_first_with_how_each_conversation_opened(world):  # noqa: F811
    _save(world, SOLO, passed=False, note="lost the price filter")
    _save(world, RUNNING, passed=True, note="fine")
    body = _notes(world)
    assert [n["id"] for n in body["notes"]] == [SOLO, RUNNING]
    first = body["notes"][0]
    assert (first["title"], first["source"], first["kind"], first["passed"]) == ("question solo-1", "chat", "conversation", False)
    assert body["modes"] == []
    assert _notes(world, "mallory")["notes"] == []             # another admin sees only their own
    assert _get(world, "notes", "bob").status_code == 403


def test_a_failure_mode_gets_a_definition_and_examples_and_is_counted(world):  # noqa: F811
    _five_notes(world)
    r = world["client"].put(f"{REVIEW}/modes", params={"name": " Missing  Constraint. "}, headers=world["alice"],
                            json={"definition": "left out something the person asked for",
                                  "examples": [RUNNING, "c:chat:not-mine"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"mode": "missing constraint", "definition": "left out something the person asked for",
                        "examples": [RUNNING]}                 # an example must be one of the caller's reviews
    assert _post(world, "modes/assign", mode="missing constraint", unit_ids=[RUNNING, SOLO]).json()["changed"] == [RUNNING, SOLO]
    row = _notes(world)["modes"][0]
    assert (row["mode"], row["count"], row["share_of_reviewed"], row["share_of_failed"], row["defined"]) == (
        "missing constraint", 2, 0.4, 0.4, True)
    assert _notes(world, "mallory")["modes"] == []


def test_marking_a_mode_skips_what_cannot_carry_it(world):  # noqa: F811
    _save(world, RUNNING, passed=False, note="dropped the filter")
    _save(world, SOLO, passed=True, note="fine")
    out = _post(world, "modes/assign", mode="missing constraint", unit_ids=[RUNNING, SOLO, JOURNAL, RUNNING]).json()
    assert out["changed"] == [RUNNING]
    assert out["skipped"] == [{"id": SOLO, "why": "marked acceptable"}, {"id": JOURNAL, "why": "not reviewed"}]
    assert _post(world, "modes/assign", mode="missing constraint", unit_ids=[RUNNING], present=False).json()["changed"] == [RUNNING]
    assert _notes(world)["notes"][0]["failure_modes"] == []
    # another admin cannot mark the caller's reviews
    assert _post(world, "modes/assign", "mallory", mode="x", unit_ids=[RUNNING]).json()["changed"] == []


def test_moving_notes_to_a_new_mode_splits_the_old_one(world):  # noqa: F811
    _five_notes(world)
    _post(world, "modes/assign", mode="bad output", unit_ids=[RUNNING, SOLO, JOURNAL])
    _post(world, "modes/assign", mode="wrong tone", unit_ids=[JOURNAL], replaces="bad output")
    modes = {n["id"]: n["failure_modes"] for n in _notes(world)["notes"]}
    assert modes[JOURNAL] == ["wrong tone"]
    assert modes[RUNNING] == ["bad output"]
    assert [(m["mode"], m["count"]) for m in _notes(world)["modes"]] == [("bad output", 2), ("wrong tone", 1)]


def test_renaming_carries_the_definition_and_merging_pools_the_examples(world):  # noqa: F811
    _five_notes(world)
    put = lambda name, **body: world["client"].put(f"{REVIEW}/modes", params={"name": name}, json=body, headers=world["alice"])  # noqa: E731
    put("lost filter", definition="a filter was dropped", examples=[RUNNING])
    _post(world, "modes/assign", mode="lost filter", unit_ids=[RUNNING])
    _post(world, "modes/rename", old="lost filter", new="missing constraint")
    row = _notes(world)["modes"][0]
    assert (row["mode"], row["definition"], row["examples"], row["count"]) == ("missing constraint", "a filter was dropped", [RUNNING], 1)
    put("ignored price", definition="", examples=[SOLO])
    _post(world, "modes/assign", mode="ignored price", unit_ids=[SOLO])
    _post(world, "modes/rename", old="ignored price", new="missing constraint")
    rows = _notes(world)["modes"]
    assert [(r["mode"], r["count"], r["examples"]) for r in rows] == [("missing constraint", 2, [RUNNING, SOLO])]


def test_deleting_a_mode_keeps_the_reviews(world):  # noqa: F811
    _five_notes(world)
    _post(world, "modes/assign", mode="wrong tone", unit_ids=[JOURNAL, PITCH_1])
    r = world["client"].delete(f"{REVIEW}/modes", params={"name": "wrong tone"}, headers=world["alice"])
    assert r.json() == {"mode": "wrong tone", "changed": 2}
    body = _notes(world)
    assert body["modes"] == []
    assert len(body["notes"]) == 5


def test_notes_group_by_similarity_and_each_note_is_embedded_once(world):  # noqa: F811
    fake = world["client"].app.state.container.embedding_adapter = FakeEmbedder()
    _five_notes(world)
    out = _post(world, "clusters").json()
    assert (out["k"], out["embedded"], out["notes"]) == (3, 5, 5)
    cluster = {p["id"]: p["cluster"] for p in out["points"]}
    assert cluster[RUNNING] == cluster[SOLO]
    assert cluster[JOURNAL] == cluster[PITCH_1]
    assert len({cluster[RUNNING], cluster[JOURNAL], cluster[PITCH_2]}) == 3
    assert sorted(c["size"] for c in out["clusters"]) == [1, 2, 2]
    assert all(set(c["representatives"]) <= set(cluster) for c in out["clusters"])
    # a second request reuses what is stored; only an edited note is embedded again
    assert _post(world, "clusters", k=2).json()["embedded"] == 0
    _save(world, PITCH_2, passed=False, note="tone is off, and it invented a pool")
    assert _post(world, "clusters").json()["embedded"] == 1
    assert [len(batch) for batch in fake.calls] == [5, 1]


def test_grouping_leaves_out_acceptable_traces_and_needs_enough_notes(world):  # noqa: F811
    fake = world["client"].app.state.container.embedding_adapter = FakeEmbedder()
    _five_notes(world)
    _save(world, PITCH_2, passed=True, note="fine, pool is real")
    out = _post(world, "clusters").json()
    assert out["notes"] == 4
    assert PITCH_2 not in {p["id"] for p in out["points"]}
    assert _post(world, "clusters", include_passed=True).json()["notes"] == 5
    _save(world, PITCH_1, passed=None, note="", failure_modes=[])        # removes the review
    out = _post(world, "clusters").json()
    assert (out["points"], out["notes"], out["needed"]) == ([], 3, 4)
    assert fake.calls
    assert _post(world, "clusters", "mallory").json()["notes"] == 0
    assert _post(world, "clusters", "bob").status_code == 403


def test_grouping_without_an_embedding_model_says_so(world):  # noqa: F811
    world["client"].app.state.container.embedding_adapter = None
    _five_notes(world)
    assert _post(world, "clusters").status_code == 503


def test_two_first_saves_arriving_together_do_not_fail(world, monkeypatch):  # noqa: F811
    """A note saved as its box loses focus and a verdict clicked at once: both find no review
    and both try to create one. The second must update the first's row, not error."""
    from agent_system.adapters.inbound.api.routes import evals

    real, calls = evals._review_row, []

    async def blind_once(session, unit, user_id):
        calls.append(unit.id)
        if len(calls) == 2:
            return None                    # the second save looks before the first has committed
        return await real(session, unit, user_id)

    assert _save(world, SOLO, passed=None, note="lost the price filter").status_code == 200
    monkeypatch.setattr(evals, "_review_row", blind_once)
    calls.append("warm-up")
    r = _save(world, SOLO, passed=False, note="lost the price filter")
    assert r.status_code == 200, r.text
    assert r.json()["review"]["passed"] is False
    monkeypatch.setattr(evals, "_review_row", real)
    assert [n["passed"] for n in _notes(world)["notes"]] == [False]


# -- one round of analysis: only reviews first saved from a date on ------------------------------


def _backdate(world, days):  # noqa: F811
    """Make every review saved so far look `days` old, the way reviews from an earlier round do."""
    import sqlite3

    with sqlite3.connect(world["db_path"]) as db:
        db.execute("UPDATE conversation_reviews SET created_at = datetime(created_at, ?), updated_at = datetime(updated_at, ?)",
                   (f"-{days} days", f"-{days} days"))
        db.execute("UPDATE trace_reviews SET created_at = datetime(created_at, ?), updated_at = datetime(updated_at, ?)",
                   (f"-{days} days", f"-{days} days"))


def _yesterday():
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) - timedelta(days=1)).isoformat()


def test_a_round_leaves_out_earlier_reviews_and_says_how_many(world):  # noqa: F811
    _save(world, RUNNING, passed=False, note="dropped the pet filter from the search", failure_modes=["lost a filter"])
    _save(world, JOURNAL, passed=True, note="")
    _backdate(world, days=10)
    _save(world, SOLO, passed=False, note="tone too casual for a hard day", failure_modes=["wrong tone"])

    everything = _notes(world)
    assert {n["id"] for n in everything["notes"]} == {RUNNING, JOURNAL, SOLO}
    assert everything["hidden"] == 0

    r = _get(world, "notes", since=_yesterday())
    assert r.status_code == 200, r.text
    this_round = r.json()
    assert [n["id"] for n in this_round["notes"]] == [SOLO]
    assert this_round["hidden"] == 2
    counted = {m["mode"]: m["count"] for m in this_round["modes"]}
    assert counted == {"wrong tone": 1}                      # a mode only earlier reviews carry is not in the round


def test_a_mode_with_a_definition_stays_listed_in_a_round_that_has_not_met_it_yet(world):  # noqa: F811
    _save(world, RUNNING, passed=False, note="dropped the pet filter", failure_modes=["lost a filter"])
    world["client"].put(f"{REVIEW}/modes", params={"name": "lost a filter"}, headers=world["alice"],
                        json={"definition": "A limit the person set is gone from a later step.", "examples": []})
    _backdate(world, days=10)
    modes = _get(world, "notes", since=_yesterday()).json()["modes"]
    assert [(m["mode"], m["count"], m["defined"]) for m in modes] == [("lost a filter", 0, True)]


def test_renaming_a_mode_does_not_pull_earlier_reviews_into_the_round(world):  # noqa: F811
    _save(world, RUNNING, passed=False, note="dropped the pet filter", failure_modes=["lost a filter"])
    _backdate(world, days=10)
    r = world["client"].post(f"{REVIEW}/modes/rename", headers=world["alice"], json={"old": "lost a filter", "new": "dropped constraint"})
    assert r.status_code == 200, r.text                      # this touches the old review's updated_at
    this_round = _get(world, "notes", since=_yesterday()).json()
    assert this_round["notes"] == []
    assert this_round["hidden"] == 1


def test_grouping_by_similarity_uses_only_the_round(world):  # noqa: F811
    embedder = FakeEmbedder()
    world["client"].app.state.container.embedding_adapter = embedder
    _five_notes(world)
    _backdate(world, days=10)
    r = _post(world, "clusters", since=_yesterday())
    assert r.status_code == 200, r.text
    assert r.json()["points"] == []                          # nothing in the round yet
    assert embedder.calls == []                              # and nothing was sent to the embedding model
    assert len(_post(world, "clusters").json()["points"]) == 5


def test_a_round_start_with_a_timezone_is_understood(world):  # noqa: F811
    _save(world, SOLO, passed=False, note="tone too casual")
    assert len(_get(world, "notes", since="2000-01-01T00:00:00-06:00").json()["notes"]) == 1
    assert _get(world, "notes", since="2999-01-01T06:00:00.000Z").json()["notes"] == []
    assert _get(world, "notes", since="not a date").status_code == 422
