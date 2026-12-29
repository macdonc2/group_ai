"""The news labeller: a batch of stories in, one checked label for each out.

The model has no tools and returns only values from fixed lists plus a short reason, so text in
a story has nothing to act on. It does not decide what is shown: `domain/news/filter.py` does.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior

from agent_system.adapters.outbound.llm.chat_agent import _untrusted
from agent_system.adapters.outbound.llm.failures import _codes
from agent_system.adapters.outbound.prompts.news import LABEL as INSTRUCTIONS
from agent_system.domain.news.models import StoryLabel, Topic

_REFUSED_TEXT_CODES = {"invalid_prompt", "content_filter", "content_policy_violation"}


class StoryText(BaseModel):
    """What the model is shown of one story."""

    site: str
    usual_topic: Topic
    title: str
    text: str = ""


class RefLabel(StoryLabel):
    ref: int


class LabelSheet(BaseModel):
    labels: list[RefLabel]


@dataclass(frozen=True)
class LabelDeps:
    count: int           # the refs are 1 to count


news_agent: Agent[LabelDeps, LabelSheet] = Agent(
    deps_type=LabelDeps,
    output_type=LabelSheet,
    instructions=INSTRUCTIONS,
    name="news",
    retries={"output": 2},
)


def usable(sheet: LabelSheet, count: int) -> dict[int, StoryLabel]:
    """The labels that belong to exactly one story. A ref labelled twice is not trusted at all."""
    times = Counter(label.ref for label in sheet.labels)
    return {label.ref: StoryLabel(**label.model_dump(exclude={"ref"})) for label in sheet.labels
            if times[label.ref] == 1 and 1 <= label.ref <= count}


@news_agent.output_validator
def _one_label_each(ctx: RunContext[LabelDeps], sheet: LabelSheet) -> LabelSheet:
    good = usable(sheet, ctx.deps.count)
    missing = [ref for ref in range(1, ctx.deps.count + 1) if ref not in good]
    # On the last try the good labels are kept; the stories left over count as failed.
    if missing and ctx.retry < ctx.max_retries:
        raise ModelRetry(f"Return exactly one label for each ref from 1 to {ctx.deps.count}. "
                         f"Missing or repeated: {', '.join(map(str, missing))}.")
    return sheet


def stories_text(stories: Sequence[StoryText]) -> str:
    lines = (json.dumps({"ref": ref, **story.model_dump(mode="json")}, ensure_ascii=False)
             for ref, story in enumerate(stories, start=1))
    return _untrusted("news", "\n".join(lines))


async def label_stories(stories: Sequence[StoryText], *, model: Any) -> list[StoryLabel | None]:
    """One label per story, in order; None where the model gave no usable one. Raises when the
    whole call failed."""
    result = await news_agent.run(stories_text(stories), deps=LabelDeps(count=len(stories)), model=model)
    good = usable(result.output, len(stories))
    return [good.get(ref) for ref in range(1, len(stories) + 1)]


def about_the_text(exc: BaseException) -> bool:
    """True when the failure may come from one story's text (the answer never fitted, or the
    provider refused the wording), so the other stories are worth sending without it."""
    return isinstance(exc, UnexpectedModelBehavior) or (
        isinstance(exc, ModelHTTPError) and bool(_codes(exc.body) & _REFUSED_TEXT_CODES))
