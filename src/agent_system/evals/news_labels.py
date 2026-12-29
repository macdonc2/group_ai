"""Does the news filter show and hide the right stories? Real model, no database.

Every headline in `news_fixtures/headlines.yaml` is labelled the way the app does it, and the
app's own rule (`domain/news/filter.py`) decides. The cases say where the line was drawn, so
the output is also the quickest way to see that line and to move it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

from agent_system.adapters.outbound.llm.news_agent import StoryText, label_stories
from agent_system.domain.news.filter import is_shown, placed
from agent_system.domain.news.models import StoryLabel, Topic
from agent_system.domain.news.sources import SOURCE_BY_ID

FIXTURE = Path(__file__).parent / "news_fixtures" / "headlines.yaml"


class HeadlineCase(BaseModel, extra="forbid"):
    id: str
    source: str
    title: str
    text: str
    expect: Literal["show", "hide"]
    topic: Topic | None = None
    close_call: bool = False
    real: bool = False

    def story(self) -> StoryText:
        source = SOURCE_BY_ID[self.source]
        return StoryText(site=source.name, usual_topic=source.topic, title=self.title, text=self.text)


def load_cases(path: Path = FIXTURE) -> list[HeadlineCase]:
    return [HeadlineCase.model_validate(case) for case in yaml.safe_load(path.read_text())["cases"]]


def passed(case: HeadlineCase, label: StoryLabel | None) -> bool:
    """A story without a label is hidden in the app, but here it is a failure either way."""
    return (label is not None and is_shown(label) == (case.expect == "show")
            and case.topic in (None, placed(label, SOURCE_BY_ID[case.source]).topic))


async def run_news_labels(*, model: Any, repeats: int = 1) -> list[tuple[HeadlineCase, StoryLabel | None]]:
    cases = load_cases()
    results: list[tuple[HeadlineCase, StoryLabel | None]] = []
    for _ in range(repeats):
        labels = await label_stories([case.story() for case in cases], model=model)
        results += zip(cases, labels, strict=True)
    return results
