"""Agent interaction API routes."""

import asyncio
import logging
import time
from typing import Any
from collections.abc import AsyncGenerator

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from agent_system.adapters.inbound.api.auth import authenticate_token
from agent_system.adapters.outbound.fsm.workflow import requested_engine
from agent_system.adapters.outbound.llm.personas import is_valid_persona
from agent_system.adapters.inbound.api.dependencies import (
    ContainerDep,
    SettingsDep,
    CurrentUserId,
    SessionDep,
)
from agent_system.adapters.inbound.api.schemas import (
    AgentRequest,
    AgentResponse,
    StreamEvent,
    SuggestionRead,
)
from agent_system.adapters.outbound.persistence import (
    SQLAlchemyConversationRepository,
    SQLAlchemyPlanRepository,
    SQLAlchemyUserRepository,
)
from agent_system.domain.entities import Conversation, User
from agent_system.domain.value_objects import ConversationId, Message, UserId
from agent_system.adapters.outbound.persistence.trace_repository import save_turn_trace, trace_token_count

router = APIRouter(prefix="/agent", tags=["agent"])
logger = logging.getLogger(__name__)


def setup_user_api_key(user: User, settings) -> str:
    """Choose the API key for the user. The caller passes it on; nothing global is set.

    Priority: system key (from env/config) > user's personal encrypted key.
    This ensures the centrally managed key is always used when available,
    while still allowing user-provided keys as a fallback.

    Args:
        user: The current user
        settings: Application settings

    Returns:
        The API key being used

    Raises:
        ValueError: If no API key is available (neither system nor user key)
    """
    api_key: str | None = None

    # Prefer the system-wide key when available (centrally managed & verified)
    if settings.openai_api_key:
        api_key = settings.openai_api_key
        logger.debug("Using system API key for %s", user.id)

    # Fall back to user's personal encrypted key
    if not api_key and user.has_api_key():
        try:
            from agent_system.composition_root.config import get_api_key_encryption
            encryption = get_api_key_encryption()
            decrypted_key = encryption.decrypt(user.encrypted_openai_api_key)
            api_key = decrypted_key
            logger.debug("Using user's personal API key for %s", user.id)
        except Exception as e:
            logger.warning("Failed to decrypt user API key: %s", e)
            api_key = None

    if not api_key:
        raise ValueError(
            "No OpenAI API key available. Please configure your API key in Settings."
        )

    return api_key


def _chat_image_store(container, settings):
    """Where chat replies keep the images they show, or None when CHAT_IMAGES is off."""
    if not settings.chat_images:
        return None
    from agent_system.adapters.outbound.persistence import SQLAlchemyChatImageStore

    return SQLAlchemyChatImageStore(container.database.session)


def _turn_totals(trace) -> dict | None:
    """Duration, tokens and cost of the finished turn, for the chat's trace panel. Never raises."""
    if trace is None:
        return None
    try:
        from agent_system.adapters.outbound.telemetry.steps import engine_of, turn_summary

        data = trace.to_dict()
        return {"engine": engine_of(data), **turn_summary(data)}
    except Exception:  # noqa: BLE001 - totals are a nicety; the reply must still be sent
        logger.debug("turn totals failed", exc_info=True)
        return None


@router.post("/chat", response_model=AgentResponse)
async def chat_with_agent(
    data: AgentRequest,
    current_user_id: CurrentUserId,
    session: SessionDep,
    container: ContainerDep,
    settings: SettingsDep,
) -> AgentResponse:
    """Send a message to the agent and get a response.
    
    This endpoint handles the main agent interaction flow:
    1. Get or create conversation
    2. Add user message
    3. Run the FSM agent workflow with real LLM calls
    4. Return the response with suggestions
    """
    from agent_system.adapters.outbound.fsm import (
        AgentDependencies,
        WorkflowState,
        run_agent_workflow,
    )
    
    user_repo = SQLAlchemyUserRepository(session)
    conv_repo = SQLAlchemyConversationRepository(session)
    plan_repo = SQLAlchemyPlanRepository(session)
    
    # Get user (or create a test user for development)
    user = await user_repo.get(UserId.from_string(current_user_id))
    if not user:
        # Create a test user for development
        user = User.create(
            email="test@example.com",
            hashed_password="test",
        )
        user = user.model_copy(update={"id": UserId.from_string(current_user_id)})
        await user_repo.save(user)
    
    # Set up user's API key early (needed for title generation and workflow)
    api_key = setup_user_api_key(user, settings)
    
    # Get or create conversation
    is_new_conversation = False
    if data.conversation_id:
        conversation = await conv_repo.get(
            ConversationId.from_string(data.conversation_id)
        )
        if not conversation or str(conversation.user_id) != current_user_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found",
            )
    else:
        conversation = Conversation.create(user_id=user.id)
        await conv_repo.save(conversation)
        is_new_conversation = True
    
    # Add user message to conversation; remember which voice it was spoken in
    user_message = Message.user(data.message)
    conversation = conversation.add_message(user_message)
    conversation = conversation.with_persona(data.persona if is_valid_persona(data.persona) else None)
    
    # Generate title for new conversations (using user's API key)
    if is_new_conversation:
        from agent_system.adapters.outbound.llm import generate_conversation_title
        try:
            title = await generate_conversation_title(data.message, api_key=api_key)
            conversation = conversation.update_metadata(title=title)
        except Exception:
            # Use first few words as fallback
            words = data.message.split()[:5]
            conversation = conversation.update_metadata(title=" ".join(words))
    
    # Get active plan if any
    current_plan = None
    if conversation.active_plan_id:
        current_plan = await plan_repo.get(conversation.active_plan_id)
    
    # Create workflow state
    state = WorkflowState(
        user=user,
        conversation=conversation,
        current_plan=current_plan,
    )
    
    # Create embedding adapter using user's API key if not available from container
    embedding_port = container.embedding_adapter
    if embedding_port is None and api_key:
        from agent_system.adapters.outbound.embedding import OpenAIEmbeddingAdapter
        embedding_port = OpenAIEmbeddingAdapter(api_key=api_key)
    
    # Create dependencies for the workflow
    deps = AgentDependencies(
        llm_port=None,  # Using PydanticAI agents directly
        user_repository=user_repo,
        conversation_repository=conv_repo,
        plan_repository=plan_repo,
        knowledge_graph_port=container.knowledge_graph_adapter,
        google_calendar=container.google_calendar_adapter,
        session_factory=container.database.session,
        chat_image_store=_chat_image_store(container, settings),
        embedding_port=embedding_port,
        openai_api_key=api_key,
        default_model=settings.default_model,
        fallback_model=settings.fallback_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        persona=data.persona if is_valid_persona(data.persona) else None,
    )
    
    # Run the FSM workflow
    try:
        result = await run_agent_workflow(data.message, state, deps)
        
        # Add assistant response to conversation (include tool calls for history)
        from agent_system.domain.value_objects.message import ToolCall
        tool_calls = [
            ToolCall(tool_name=tool, arguments=result.tool_arguments, result=result.tool_result)
            for tool in result.tools_used
        ]
        assistant_message = Message.assistant(result.response, tool_calls=tool_calls)
        conversation = conversation.add_message(assistant_message, token_count=trace_token_count(deps.trace))
        await conv_repo.update(conversation)
        await save_turn_trace(deps.trace, user_id=str(user.id), conversation_id=str(conversation.id), session=session)
        
        # Convert suggestions
        suggestions = [
            SuggestionRead(
                title=s.title,
                description=s.description,
                relevance_score=s.relevance_score,
                action_type=s.action_type,
            )
            for s in result.suggestions
        ]
        
        return AgentResponse(
            response=result.response,
            conversation_id=str(conversation.id),
            suggestions=suggestions,
            plan_created=result.plan_created,
            plan_updated=result.plan_updated,
            tools_used=result.tools_used,
        )
        
    except Exception as e:
        # Fallback response on error
        error_response = f"I encountered an issue processing your request: {str(e)[:100]}. Please try again."
        
        assistant_message = Message.assistant(error_response)
        conversation = conversation.add_message(assistant_message)
        await conv_repo.update(conversation)
        
        return AgentResponse(
            response=error_response,
            conversation_id=str(conversation.id),
            suggestions=[
                SuggestionRead(
                    title="Try again",
                    description="Please rephrase your request",
                    relevance_score=0.8,
                    action_type="retry",
                )
            ],
            plan_created=False,
            plan_updated=False,
            tools_used=[],
        )


async def _stream_chat(
    *,
    message: str,
    conversation_id: str | None,
    persona: str | None,
    engine: str | None,
    current_user_id: str,
    session: Any,
    container: Any,
    settings: Any,
) -> StreamingResponse:
    """One chat turn as Server-Sent Events: workflow steps as they happen, then the reply.

    Events: node_start, node_complete, tool_result, response (last, after the turn is saved), error.
    Both routes below end here; they differ only in where the message and the sign-in come from.
    """
    
    from agent_system.adapters.outbound.fsm import (
        AgentDependencies,
        WorkflowState,
        run_agent_workflow,
    )
    
    user_repo = SQLAlchemyUserRepository(session)
    conv_repo = SQLAlchemyConversationRepository(session)
    plan_repo = SQLAlchemyPlanRepository(session)
    
    # Event queue for streaming
    event_queue: asyncio.Queue[StreamEvent | None] = asyncio.Queue()
    
    async def event_callback(
        event_type: str,
        node_name: str,
        msg: str,
        data: dict | None,
    ) -> None:
        """Callback to emit events to the queue."""
        if event_type == "response":
            # The workflow announces its reply before this route has saved the conversation.
            # The browser closes the stream on "response", and that hang-up cancels the save,
            # losing the turn. The route sends its own "response" below, after saving.
            return
        event = StreamEvent(
            event_type=event_type,
            node_name=node_name,
            message=msg,
            data=data,
            timestamp=time.time(),
        )
        await event_queue.put(event)
    
    async def run_workflow() -> None:
        """Run the workflow and push events to queue."""
        try:
            # Get user
            user = await user_repo.get(UserId.from_string(current_user_id))
            if not user:
                user = User.create(email="test@example.com", hashed_password="test")
                user = user.model_copy(update={"id": UserId.from_string(current_user_id)})
                await user_repo.save(user)
            
            # Set up user's API key early (needed for title generation and workflow)
            api_key = setup_user_api_key(user, settings)
            
            # Get or create conversation
            if conversation_id:
                conversation = await conv_repo.get(ConversationId.from_string(conversation_id))
                if not conversation or str(conversation.user_id) != current_user_id:
                    await event_queue.put(StreamEvent(
                        event_type="error",
                        node_name=None,
                        message="Conversation not found",
                        data=None,
                        timestamp=time.time(),
                    ))
                    await event_queue.put(None)
                    return
            else:
                conversation = Conversation.create(user_id=user.id)
                await conv_repo.save(conversation)
                
                # Emit conversation_id immediately so the frontend can
                # associate subsequent messages with this conversation even
                # if the SSE stream drops before the final response event.
                await event_queue.put(StreamEvent(
                    event_type="conversation_created",
                    node_name=None,
                    message="Conversation created",
                    data={"conversation_id": str(conversation.id)},
                    timestamp=time.time(),
                ))
                
                # Generate title for new conversation (using user's API key)
                from agent_system.adapters.outbound.llm import generate_conversation_title
                try:
                    title = await generate_conversation_title(message, api_key=api_key)
                    conversation = conversation.update_metadata(title=title)
                except Exception:
                    words = message.split()[:5]
                    conversation = conversation.update_metadata(title=" ".join(words))
            
            # Add user message
            user_message = Message.user(message)
            conversation = conversation.add_message(user_message)
            conversation = conversation.with_persona(persona if is_valid_persona(persona) else None)
            
            # Get active plan
            current_plan = None
            if conversation.active_plan_id:
                current_plan = await plan_repo.get(conversation.active_plan_id)
            
            # Create workflow state
            state = WorkflowState(
                user=user,
                conversation=conversation,
                current_plan=current_plan,
            )
            
            # Create embedding adapter using user's API key if not available from container
            embedding_port = container.embedding_adapter
            if embedding_port is None and api_key:
                from agent_system.adapters.outbound.embedding import OpenAIEmbeddingAdapter
                embedding_port = OpenAIEmbeddingAdapter(api_key=api_key)
            
            # Create dependencies with event callback
            deps = AgentDependencies(
                llm_port=None,
                user_repository=user_repo,
                conversation_repository=conv_repo,
                plan_repository=plan_repo,
                knowledge_graph_port=container.knowledge_graph_adapter,
                google_calendar=container.google_calendar_adapter,
                session_factory=container.database.session,
                chat_image_store=_chat_image_store(container, settings),
                embedding_port=embedding_port,
                openai_api_key=api_key,
                default_model=settings.default_model,
                fallback_model=settings.fallback_model,
                temperature=settings.temperature,
                max_tokens=settings.max_tokens,
                event_callback=event_callback,
                persona=persona if is_valid_persona(persona) else None,
                chat_engine=requested_engine(engine, user),
            )
            
            # Run workflow
            result = await run_agent_workflow(message, state, deps)
            
            # Save conversation with response (include tool calls for history)
            from agent_system.domain.value_objects.message import ToolCall
            tool_calls = [
                ToolCall(tool_name=tool, arguments=result.tool_arguments, result=result.tool_result)
                for tool in result.tools_used
            ]
            assistant_message = Message.assistant(result.response, tool_calls=tool_calls)
            conversation = conversation.add_message(assistant_message, token_count=trace_token_count(deps.trace))
            await conv_repo.update(conversation)
            await save_turn_trace(deps.trace, user_id=str(user.id), conversation_id=str(conversation.id), session=session)
            
            # Send final response event with full response and suggestions
            await event_queue.put(StreamEvent(
                event_type="response",
                node_name=None,
                message="Response complete",
                data={
                    "response": result.response,
                    "conversation_id": str(conversation.id),
                    "suggestions": [
                        {
                            "title": s.title,
                            "description": s.description,
                            "relevance_score": s.relevance_score,
                            "action_type": s.action_type,
                        }
                        for s in result.suggestions
                    ],
                    "plan_created": result.plan_created,
                    "plan_updated": result.plan_updated,
                    "tools_used": result.tools_used,
                    "turn": _turn_totals(deps.trace),
                },
                timestamp=time.time(),
            ))
            
        except Exception as e:
            await event_queue.put(StreamEvent(
                event_type="error",
                node_name=None,
                message=str(e)[:200],
                data=None,
                timestamp=time.time(),
            ))
        finally:
            # Signal end of stream
            await event_queue.put(None)
    
    async def event_generator() -> AsyncGenerator[str, None]:
        """Generate SSE events from queue."""
        # Start workflow in background
        task = asyncio.create_task(run_workflow())
        
        try:
            while True:
                event = await event_queue.get()
                if event is None:
                    break
                yield event.to_sse()
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/stream")
async def chat_with_agent_stream_post(
    data: AgentRequest,
    current_user_id: CurrentUserId,
    session: SessionDep,
    container: ContainerDep,
    settings: SettingsDep,
) -> StreamingResponse:
    """Stream a chat turn. The message travels in the request body and the sign-in in the
    Authorization header, so a long message (a pasted document) is not limited by the length of a
    web address, and neither the message nor the token appears in a URL or an access log.
    This is the route the chat screen uses; the browser reads the stream with fetch.
    """
    return await _stream_chat(message=data.message, conversation_id=data.conversation_id, persona=data.persona,
                              engine=data.engine, current_user_id=current_user_id, session=session,
                              container=container, settings=settings)


@router.get("/chat/stream")
async def chat_with_agent_stream(
    message: str = Query(..., description="User message"),
    conversation_id: str | None = Query(None, description="Conversation ID"),
    token: str | None = Query(None, description="Auth token for SSE (EventSource can't send headers)"),
    persona: str | None = Query(None, description="Optional wrestler persona key"),
    engine: str | None = Query(None, description='Chat engine for this message, "fsm" or "loop" (superusers only)'),
    session: SessionDep = None,
    container: ContainerDep = None,
    settings: SettingsDep = None,
) -> StreamingResponse:
    """The older form of the route above, for a browser tab still running a page loaded before the
    change: message and token in the query string, read with EventSource. A message of roughly ten
    thousand characters or more does not fit in a URL and is dropped before it reaches this code.
    """
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token required")
    token_data = await authenticate_token(token, settings.secret_key)
    if token_data is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return await _stream_chat(message=message, conversation_id=conversation_id, persona=persona, engine=engine,
                              current_user_id=token_data.user_id, session=session, container=container,
                              settings=settings)
