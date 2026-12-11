"""LLM agent for generating group summaries and extracting themes."""

from typing import Annotated

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from agent_system.adapters.outbound.prompts.groups import (
    SOCIAL_MATCHING as SOCIAL_MATCHING_PROMPT,
)
from agent_system.adapters.outbound.prompts.groups import (
    SUMMARY as GROUP_SUMMARY_PROMPT,
)


class ThemeSummary(BaseModel):
    """A theme or topic from group conversations."""

    theme: Annotated[str, Field(description="Brief name of the theme (e.g., 'Project planning', 'Weekend activities')")]
    description: Annotated[str, Field(description="Short description of what was discussed about this theme")]
    relevance: Annotated[float, Field(ge=0.0, le=1.0, description="How prominent this theme is (0.0-1.0)")]
    active_participants: Annotated[list[str], Field(default_factory=list, description="Names/IDs of users who discussed this theme")]


class GroupSummaryResult(BaseModel):
    """Result of group summary generation."""

    overall_summary: Annotated[str, Field(description="2-3 sentence summary of the group's recent activity")]
    themes: Annotated[list[ThemeSummary], Field(default_factory=list, description="Main themes discussed (max 5)")]
    active_topics: Annotated[list[str], Field(default_factory=list, description="Currently active topics that might benefit from follow-up")]
    mood: Annotated[str, Field(description="Overall mood/tone of conversations (e.g., 'productive', 'casual', 'planning-focused')")]
    notable_moments: Annotated[list[str], Field(default_factory=list, description="Any notable decisions, agreements, or highlights")]




def create_group_summarizer_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent[None, GroupSummaryResult]:
    """Create an agent for generating group summaries.
    
    Args:
        model: The LLM model to use
        
    Returns:
        PydanticAI Agent configured for group summarization
    """
    from agent_system.adapters.outbound.llm.agents import _get_model

    return Agent(
        _get_model(model, api_key),
        output_type=GroupSummaryResult,
        system_prompt=GROUP_SUMMARY_PROMPT,
    )


async def generate_group_summary(
    messages_text: str,
    model: str = "openai:gpt-5.2",
    api_key: str | None = None,
) -> GroupSummaryResult:
    """Generate a summary of group conversations.
    
    Args:
        messages_text: Formatted text of recent messages
        model: The LLM model to use
        
    Returns:
        GroupSummaryResult with themes and insights
    """
    agent = create_group_summarizer_agent(model, api_key)
    result = await agent.run(messages_text)
    return result.output


class SocialMatchResult(BaseModel):
    """Result of social matching analysis."""

    suggestions: Annotated[
        list["SocialSuggestion"],
        Field(default_factory=list, description="Social activity suggestions")
    ]
    common_interests: Annotated[
        list[str],
        Field(default_factory=list, description="Interests shared by multiple members")
    ]
    potential_collaborations: Annotated[
        list[str],
        Field(default_factory=list, description="Areas where members could collaborate")
    ]


class SocialSuggestion(BaseModel):
    """A suggestion for social activity or connection."""

    title: Annotated[str, Field(description="Brief title for the suggestion")]
    description: Annotated[str, Field(description="What the suggestion is about")]
    suggested_participants: Annotated[list[str], Field(default_factory=list, description="Who might be interested")]
    reason: Annotated[str, Field(description="Why this is suggested based on conversations")]
    activity_type: Annotated[str, Field(description="Type: social, collaborative, learning, fun")]




def create_social_matcher_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent[None, SocialMatchResult]:
    """Create an agent for social matching and suggestions.
    
    Args:
        model: The LLM model to use
        
    Returns:
        PydanticAI Agent configured for social matching
    """
    from agent_system.adapters.outbound.llm.agents import _get_model

    return Agent(
        _get_model(model, api_key),
        output_type=SocialMatchResult,
        system_prompt=SOCIAL_MATCHING_PROMPT,
    )


async def generate_social_suggestions(
    context_text: str,
    model: str = "openai:gpt-5.2",
    api_key: str | None = None,
) -> SocialMatchResult:
    """Generate social suggestions for a group.
    
    Args:
        context_text: Formatted text of conversations, events, and member info
        model: The LLM model to use
        
    Returns:
        SocialMatchResult with suggestions
    """
    agent = create_social_matcher_agent(model, api_key)
    result = await agent.run(context_text)
    return result.output
