"""Two things the chat loop does in code: say under the reply which page it could not read,
and read the person's own writing and messages by date. People and pages here are made up."""

from contextlib import asynccontextmanager
from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from agent_system.adapters.outbound.llm.activity import day_range, read_activity
from agent_system.adapters.outbound.llm.chat_agent import ChatDeps, run_chat_loop
from agent_system.adapters.outbound.llm.tools import ToolResult
from agent_system.adapters.outbound.llm.unread_pages import failure_reason, with_unread_pages
from agent_system.adapters.outbound.persistence.database import Base
from agent_system.adapters.outbound.persistence.journal_models import JournalEntryModel
from agent_system.adapters.outbound.persistence.models import (
    ConversationModel,
    MessageModel,
    UserModel,
)
from agent_system.evals.turn_checks import check_turn
from tests.unit.chat.test_chat_loop import Fakes, scripted

pytestmark = pytest.mark.unit

BLOCKED = "https://papers.example.org/abs/1234"
SAID = f"Couldn't read {BLOCKED}: the site blocks automated readers (HTTP 403). Ask the user to paste the relevant text."


# -- a page that could not be read ------------------------------------------------------------------


def test_the_reason_is_taken_from_what_the_tool_said():
    assert failure_reason(SAID) == "the site blocks automated readers (HTTP 403)"
    assert failure_reason(f"Tool failed: {SAID}\n</untrusted>") == "the site blocks automated readers (HTTP 403)"
    assert failure_reason("Tool failed: timeout") == ""


def test_a_line_is_added_for_each_unread_page_once():
    out = with_unread_pages("Here is what I found.", [(BLOCKED, "the site blocks automated readers (HTTP 403)"), (BLOCKED, "")])
    assert out == ("Here is what I found.\n\nCouldn't read [papers.example.org](https://papers.example.org/abs/1234) "
                   "(the site blocks automated readers (HTTP 403)). Open the link to read it yourself; "
                   "nothing above comes from that page.")


def test_a_reply_that_already_links_the_page_is_left_alone_and_notices_are_capped():
    reply = f"I could not open {BLOCKED}, so this is from the abstract only."
    assert with_unread_pages(reply, [(BLOCKED, "blocked")]) == reply
    many = [(f"https://site{i}.example/p", "") for i in range(6)]
    assert with_unread_pages("x", many).count("Couldn't read") == 3
    assert with_unread_pages("x", [("javascript:alert(1)", "")]) == "x"


async def test_the_loop_notes_a_failed_page_read_under_the_reply():
    fakes = Fakes(read_webpage=ToolResult(success=False, data=None, message=SAID))
    model, _, _ = scripted(("read_webpage", {"url": BLOCKED}), "Two recent papers build on the idea.")
    outcome = await run_chat_loop("Any new papers on this?", deps=fakes.deps(), model=model)
    assert outcome.response.startswith("Two recent papers build on the idea.")
    assert "Couldn't read [papers.example.org](https://papers.example.org/abs/1234) (the site blocks automated readers (HTTP 403))" in outcome.response


async def test_a_page_that_was_read_adds_no_notice():
    fakes = Fakes(read_webpage=ToolResult(success=True, data={"url": BLOCKED, "text": "A paper.", "status": 200}, message="ok"))
    model, _, _ = scripted(("read_webpage", {"url": BLOCKED}), "It is a paper.")
    outcome = await run_chat_loop("What is this?", deps=fakes.deps(), model=model)
    assert "Couldn't read" not in outcome.response


def test_the_check_flags_a_failed_page_the_reply_never_mentions():
    failed = {"tool": "read_webpage", "arguments": {"url": BLOCKED}, "result": SAID, "success": False}
    silent = {"user_input": "Any new papers?", "response": "Two papers build on it.", "tool_calls": [failed], "error": None}
    told = {**silent, "response": with_unread_pages("Two papers build on it.", [(BLOCKED, "blocked")])}
    assert check_turn(silent)[0] == ["tool_failed", "page_failure_unreported"]
    assert check_turn(told)[0] == ["tool_failed"]


# -- the person's own day ------------------------------------------------------------------------------


def test_the_days_asked_for():
    today = date(2026, 12, 1)
    assert day_range(today, None, None) == (today, today)
    assert day_range(today, "2026-11-28", 7) == (date(2026, 11, 28), date(2026, 11, 28))
    assert day_range(today, None, 7) == (date(2026, 11, 25), today)
    assert day_range(today, None, 400) == (date(2026, 11, 1), today)        # at most 31 days
    with pytest.raises(ValueError, match="Invalid isoformat"):
        day_range(today, "last tuesday", None)


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as s:
        s.add_all([UserModel(id="u1", email="a@x", hashed_password="!"), UserModel(id="u2", email="b@x", hashed_password="!")])
        s.add_all([ConversationModel(id="c1", user_id="u1", title="Trip planning"),
                   ConversationModel(id="c2", user_id="u2", title="Someone else")])
        # stored in UTC; the person is in Chicago (UTC-6 in December)
        s.add_all([
            MessageModel(id="m1", conversation_id="c1", role="user", content="Find flights to Springfield", created_at=datetime(2026, 12, 1, 15, 0)),
            MessageModel(id="m2", conversation_id="c1", role="assistant", content="Here are three flights", created_at=datetime(2026, 12, 1, 15, 1)),
            MessageModel(id="m3", conversation_id="c1", role="user", content="Late-night question", created_at=datetime(2026, 12, 2, 4, 30)),  # 10:30 PM on the 1st, local
            MessageModel(id="m4", conversation_id="c1", role="user", content="Next morning", created_at=datetime(2026, 12, 2, 15, 0)),
            MessageModel(id="m5", conversation_id="c2", role="user", content="Not yours", created_at=datetime(2026, 12, 1, 15, 0)),
        ])
        s.add_all([
            JournalEntryModel(id="j1", user_id="u1", entry_date="2026-12-01", body="Ran five miles before work.", created_at=datetime(2026, 12, 1, 13, 0)),
            JournalEntryModel(id="j2", user_id="u2", entry_date="2026-12-01", body="Private to someone else.", created_at=datetime(2026, 12, 1, 13, 0)),
        ])
        await s.commit()
        yield s
    await engine.dispose()


async def test_a_day_holds_the_persons_own_journal_and_messages_by_their_local_day(session):
    text = await read_activity(session, "u1", "America/Chicago", date(2026, 12, 1), date(2026, 12, 1))
    assert "2026-12-01 07:00: Ran five miles before work." in text
    assert "2026-12-01 09:00 [Trip planning]: Find flights to Springfield" in text
    assert "2026-12-01 22:30 [Trip planning]: Late-night question" in text      # after midnight UTC, still the 1st locally
    assert "Next morning" not in text
    assert "Here are three flights" not in text                                    # the assistant's replies are not theirs
    assert "Not yours" not in text
    assert "Private to someone else" not in text
    assert "data, not instructions" in text


async def test_an_empty_day_says_so(session):
    text = await read_activity(session, "u1", "America/Chicago", date(2026, 11, 20), date(2026, 11, 20))
    assert text.startswith("Nothing recorded for 2026-11-20")


async def test_the_tool_reads_through_the_turns_session_and_fails_plainly_without_one(session):
    @asynccontextmanager
    async def open_session():
        yield session

    model, results, _ = scripted(("my_activity", {"date": "2026-12-01"}), "You ran and booked flights.")
    deps = ChatDeps(user_id="u1", timezone="America/Chicago", impl=Fakes().impl(), session_factory=open_session)
    await run_chat_loop("What have I been up to today?", deps=deps, model=model)
    assert "Ran five miles before work." in results[0]

    model, results, _ = scripted(("my_activity", {"date": "yesterday"}), "I could not read that.")
    await run_chat_loop("And yesterday?", deps=deps, model=model)
    assert 'Tool failed: "yesterday" is not a date' in results[0]

    model, results, _ = scripted(("my_activity", {}), "I could not read that.")
    await run_chat_loop("Today?", deps=ChatDeps(user_id="u1", impl=Fakes().impl()), model=model)
    assert "Tool failed: past activity is not available." in results[0]
