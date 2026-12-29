"""Which stories are shown. The model only labels a story; this is the rule applied to the label.

The labels are stored and the rule is applied each time stories are read, so changing a set
below changes the feed at once, for stories already stored too, without asking the model again.
A story without a label is not shown.
"""

from agent_system.domain.news.models import Politics, StoryLabel, Tone

SHOWN_POLITICS = frozenset({Politics.NONE, Politics.PASSING})
SHOWN_TONES = frozenset({Tone.UPLIFTING, Tone.FUNNY, Tone.NEUTRAL, Tone.SERIOUS})


def is_shown(label: StoryLabel) -> bool:
    return label.politics in SHOWN_POLITICS and label.tone in SHOWN_TONES
