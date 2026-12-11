"""PydanticAI agent definitions."""

import os
from functools import lru_cache

from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIResponsesModel
from agent_system.adapters.outbound.llm.provider import openai_provider

from agent_system.adapters.outbound.llm.personas import persona_suffix
from agent_system.adapters.outbound.llm.schemas import (
    IntentAnalysis,
    KnowledgeExtraction,
    PlanSchema,
    ReActPlanSchema,
    ResponseGeneration,
    StepExecution,
    StepSynthesis,
    ToolSelection,
)
from agent_system.adapters.outbound.prompts.fsm import (
    COORDINATOR as COORDINATOR_SYSTEM_PROMPT,
    INTENT as INTENT_SYSTEM_PROMPT,
    KNOWLEDGE as KNOWLEDGE_SYSTEM_PROMPT,
    PLANNING as PLANNING_SYSTEM_PROMPT,
    REACT_PLANNING as REACT_PLANNING_SYSTEM_PROMPT,
    STEP_EXECUTION as STEP_EXECUTION_SYSTEM_PROMPT,
    SYNTHESIS as SYNTHESIS_SYSTEM_PROMPT,
    TOOL_SELECTION as TOOL_SYSTEM_PROMPT,
)


def _get_model(model_string: str, api_key: str | None = None) -> OpenAIResponsesModel | str:
    """Get a model instance, using api_key if provided.
    
    Uses the OpenAI Responses API: GPT-5.6/GPT-6 models reject function tools
    (which every structured-output agent here relies on) over Chat Completions
    unless reasoning is switched off.
    
    Args:
        model_string: Model string like "openai:gpt-6-astra" or "gpt-6-astra"
        api_key: Optional API key to use (if not provided, uses env var)
        
    Returns:
        OpenAIResponsesModel instance if a key is available, otherwise the
        "openai-responses:<name>" string for PydanticAI to resolve
    """
    # Extract model name from "openai:gpt-6-astra" format
    if ":" in model_string:
        _, model_name = model_string.split(":", 1)
    else:
        model_name = model_string
    
    key = api_key or os.environ.get("OPENAI_API_KEY")
    if key:
        return OpenAIResponsesModel(model_name, provider=openai_provider(key))
    
    # Return string for PydanticAI to handle (will fail if no key)
    return f"openai-responses:{model_name}"


# System prompts for each agent type









def create_coordinator_agent(model: str = "openai:gpt-5.2", api_key: str | None = None, persona: str | None = None) -> Agent:
    """Create a coordinator agent with custom model.
    
    Args:
        model: The model to use (e.g., "openai:gpt-5.2", "openai:gpt-5-mini")
        api_key: Optional API key to use
        
    Returns:
        Configured coordinator agent
    """
    return Agent(
        _get_model(model, api_key),
        name="coordinator",
        output_type=ResponseGeneration,
        system_prompt=COORDINATOR_SYSTEM_PROMPT + persona_suffix(persona),
    )


def create_streaming_coordinator_agent(model: str = "openai:gpt-5.2", api_key: str | None = None, persona: str | None = None) -> Agent:
    """Create a coordinator agent optimized for streaming (plain text output).
    
    This version uses plain text output instead of structured ResponseGeneration,
    allowing for true streaming via stream_text(). Use this for real-time response
    streaming in group chats.
    
    Args:
        model: The model to use (e.g., "openai:gpt-5.2", "openai:gpt-5-mini")
        api_key: Optional API key to use
        
    Returns:
        Configured streaming coordinator agent
    """
    return Agent(
        _get_model(model, api_key),
        name="coordinator_stream",
        output_type=str,  # Plain text for streaming support
        system_prompt=COORDINATOR_SYSTEM_PROMPT + persona_suffix(persona),
    )


def create_intent_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent:
    """Create an intent analysis agent with custom model.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured intent agent
    """
    return Agent(
        _get_model(model, api_key),
        name="intent",
        output_type=IntentAnalysis,
        system_prompt=INTENT_SYSTEM_PROMPT,
    )


def create_planning_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent:
    """Create a planning agent with custom model.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured planning agent
    """
    return Agent(
        _get_model(model, api_key),
        name="planner",
        output_type=PlanSchema,
        system_prompt=PLANNING_SYSTEM_PROMPT,
    )


def create_tool_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent:
    """Create a tool selection agent with custom model.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured tool agent
    """
    return Agent(
        _get_model(model, api_key),
        name="tool_selector",
        output_type=ToolSelection,
        system_prompt=TOOL_SYSTEM_PROMPT,
    )


def create_knowledge_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent:
    """Create a knowledge extraction agent with custom model.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured knowledge agent
    """
    return Agent(
        _get_model(model, api_key),
        name="knowledge",
        output_type=KnowledgeExtraction,
        system_prompt=KNOWLEDGE_SYSTEM_PROMPT,
    )


def create_react_planning_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent:
    """Create a ReAct-style planning agent that breaks down problems into reasoning steps.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured ReAct planning agent
    """
    return Agent(
        _get_model(model, api_key),
        name="react_planner",
        output_type=ReActPlanSchema,
        system_prompt=REACT_PLANNING_SYSTEM_PROMPT,
    )


def create_step_execution_agent(model: str = "openai:gpt-5.2", api_key: str | None = None) -> Agent:
    """Create an agent that executes a single step in ReAct style.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured step execution agent
    """
    return Agent(
        _get_model(model, api_key),
        name="react_step",
        output_type=StepExecution,
        system_prompt=STEP_EXECUTION_SYSTEM_PROMPT,
    )


def create_synthesis_agent(model: str = "openai:gpt-5.2", api_key: str | None = None, persona: str | None = None) -> Agent:
    """Create an agent that synthesizes step results into a final response.
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured synthesis agent
    """
    return Agent(
        _get_model(model, api_key),
        name="synthesis",
        output_type=StepSynthesis,
        system_prompt=SYNTHESIS_SYSTEM_PROMPT + persona_suffix(persona),
    )


def create_streaming_synthesis_agent(model: str = "openai:gpt-5.2", api_key: str | None = None, persona: str | None = None) -> Agent:
    """Create a synthesis agent optimized for streaming (plain text output).
    
    Args:
        model: The model to use
        api_key: Optional API key to use
        
    Returns:
        Configured streaming synthesis agent
    """
    return Agent(
        _get_model(model, api_key),
        name="synthesis_stream",
        output_type=str,  # Plain text for streaming support
        system_prompt=SYNTHESIS_SYSTEM_PROMPT + persona_suffix(persona),
    )


# Lazy-loaded agents (only instantiated when API key is available)
@lru_cache
def get_coordinator_agent(model: str = "openai:gpt-5.2") -> Agent:
    """Get or create the coordinator agent."""
    return create_coordinator_agent(model)


@lru_cache
def get_intent_agent(model: str = "openai:gpt-5.2") -> Agent:
    """Get or create the intent agent."""
    return create_intent_agent(model)


@lru_cache
def get_planning_agent(model: str = "openai:gpt-5.2") -> Agent:
    """Get or create the planning agent."""
    return create_planning_agent(model)


@lru_cache
def get_tool_agent(model: str = "openai:gpt-5.2") -> Agent:
    """Get or create the tool agent."""
    return create_tool_agent(model)


@lru_cache
def get_knowledge_agent(model: str = "openai:gpt-5.2") -> Agent:
    """Get or create the knowledge agent."""
    return create_knowledge_agent(model)
