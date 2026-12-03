"""Persistence adapter - SQLAlchemy implementations."""

from agent_system.adapters.outbound.persistence.chat_image_models import (
    ChatImageModel,
    SQLAlchemyChatImageStore,
)
from agent_system.adapters.outbound.persistence.database import Base, Database
from agent_system.adapters.outbound.persistence.eval_models import (
    ConversationReviewModel,
    EvalCaseResultModel,
    EvalHumanLabelModel,
    EvalRunModel,
    TraceReviewModel,
    TurnTraceModel,
)
from agent_system.adapters.outbound.persistence.group_repositories import (
    SQLAlchemyExtractedEventRepository,
    SQLAlchemyGroupConversationRepository,
    SQLAlchemyGroupRepository,
)
from agent_system.adapters.outbound.persistence.journal_models import (
    JournalEntryModel,
    JournalMessageModel,
)
from agent_system.adapters.outbound.persistence.journal_repository import (
    SQLAlchemyJournalRepository,
)
from agent_system.adapters.outbound.persistence.mappers import (
    ConversationMapper,
    ExtractedEventMapper,
    GroupConversationMapper,
    GroupMapper,
    GroupMembershipMapper,
    GroupMessageMapper,
    MessageMapper,
    PlanMapper,
    PlanStepMapper,
    UserMapper,
)
from agent_system.adapters.outbound.persistence.models import (
    ConversationModel,
    ExtractedEventModel,
    GroupConversationModel,
    GroupMembershipModel,
    GroupMessageModel,
    GroupModel,
    MessageModel,
    PlanModel,
    PlanStepModel,
    UserModel,
)
from agent_system.adapters.outbound.persistence.recipe_models import (
    IngredientImageModel,
    RecipeImageModel,
    RecipeModel,
)
from agent_system.adapters.outbound.persistence.recipe_repository import (
    SQLAlchemyRecipeRepository,
)
from agent_system.adapters.outbound.persistence.repositories import (
    SQLAlchemyConversationRepository,
    SQLAlchemyPlanRepository,
    SQLAlchemyUserRepository,
)
from agent_system.adapters.outbound.persistence.research_models import (
    ResearchAudioModel,
    ResearchFigureModel,
    ResearchJobModel,
)
from agent_system.adapters.outbound.persistence.research_repositories import (
    SQLAlchemyResearchRepository,
)
from agent_system.adapters.outbound.persistence.scam_models import (
    ScamCallModel,
    ScamItemModel,
    ScamLookupModel,
    ScamPeopleSearchLogModel,
    ScamSharedModel,
    ScamShareModel,
)
from agent_system.adapters.outbound.persistence.scam_repository import (
    SQLAlchemyScamRepository,
)

__all__ = [
    # Database
    "Base",
    "Database",
    # Models
    "UserModel",
    "ConversationModel",
    "MessageModel",
    "PlanModel",
    "PlanStepModel",
    "GroupModel",
    "GroupMembershipModel",
    "GroupConversationModel",
    "GroupMessageModel",
    "ExtractedEventModel",
    "ResearchJobModel",
    "ResearchFigureModel",
    "ResearchAudioModel",
    "TurnTraceModel",
    "TraceReviewModel",
    "ConversationReviewModel",
    "EvalHumanLabelModel",
    "EvalRunModel",
    "EvalCaseResultModel",
    "JournalEntryModel",
    "JournalMessageModel",
    "RecipeModel",
    "RecipeImageModel",
    "IngredientImageModel",
    "ScamCallModel",
    "ScamItemModel",
    "ScamLookupModel",
    "ScamPeopleSearchLogModel",
    "ScamSharedModel",
    "ScamShareModel",
    "ChatImageModel",
    # Mappers
    "UserMapper",
    "ConversationMapper",
    "MessageMapper",
    "PlanMapper",
    "PlanStepMapper",
    "GroupMapper",
    "GroupMembershipMapper",
    "GroupConversationMapper",
    "GroupMessageMapper",
    "ExtractedEventMapper",
    # Repositories
    "SQLAlchemyUserRepository",
    "SQLAlchemyConversationRepository",
    "SQLAlchemyPlanRepository",
    "SQLAlchemyGroupRepository",
    "SQLAlchemyGroupConversationRepository",
    "SQLAlchemyExtractedEventRepository",
    "SQLAlchemyResearchRepository",
    "SQLAlchemyJournalRepository",
    "SQLAlchemyRecipeRepository",
    "SQLAlchemyScamRepository",
    "SQLAlchemyChatImageStore",
]
