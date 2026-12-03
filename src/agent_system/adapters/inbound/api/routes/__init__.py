"""API routes package."""

from agent_system.adapters.inbound.api.routes.agent import router as agent_router
from agent_system.adapters.inbound.api.routes.auth import router as auth_router
from agent_system.adapters.inbound.api.routes.calendar import router as calendar_router
from agent_system.adapters.inbound.api.routes.chat_images import router as chat_images_router
from agent_system.adapters.inbound.api.routes.conversations import router as conversations_router
from agent_system.adapters.inbound.api.routes.evals import router as evals_router
from agent_system.adapters.inbound.api.routes.groups import router as groups_router
from agent_system.adapters.inbound.api.routes.journal import router as journal_router
from agent_system.adapters.inbound.api.routes.knowledge import router as knowledge_router
from agent_system.adapters.inbound.api.routes.plans import router as plans_router
from agent_system.adapters.inbound.api.routes.recipes import router as recipes_router
from agent_system.adapters.inbound.api.routes.research import router as research_router
from agent_system.adapters.inbound.api.routes.scamcalls import public_router as scam_public_router
from agent_system.adapters.inbound.api.routes.scamcalls import router as scamcalls_router
from agent_system.adapters.inbound.api.routes.tools import router as tools_router

__all__ = [
    "agent_router",
    "auth_router",
    "calendar_router",
    "chat_images_router",
    "conversations_router",
    "evals_router",
    "groups_router",
    "journal_router",
    "knowledge_router",
    "plans_router",
    "recipes_router",
    "research_router",
    "scam_public_router",
    "scamcalls_router",
    "tools_router",
]
