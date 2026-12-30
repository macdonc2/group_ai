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
    FailureModeModel,
    ReviewDiagnosisModel,
    ReviewMarkModel,
    ReviewNoteEmbeddingModel,
    TraceReviewModel,
    TurnCheckModel,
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
from agent_system.adapters.outbound.persistence.news_models import (
    NewsFeedModel,
    NewsImageModel,
    NewsLabelModel,
    NewsMarkModel,
    NewsStoryModel,
)
from agent_system.adapters.outbound.persistence.news_repository import (
    SQLAlchemyNewsRepository,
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
from agent_system.adapters.outbound.persistence.search_usage_models import SearchUsageModel

__all__ = [
    # Database
    "Base",
    "Database",
    "SearchUsageModel",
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
    "TurnCheckModel",
    "TurnTraceModel",
    "TraceReviewModel",
    "ConversationReviewModel",
    "FailureModeModel",
    "ReviewNoteEmbeddingModel",
    "ReviewMarkModel",
    "ReviewDiagnosisModel",
    "EvalHumanLabelModel",
    "EvalRunModel",
    "EvalCaseResultModel",
    "JournalEntryModel",
    "JournalMessageModel",
    "NewsStoryModel",
    "NewsImageModel",
    "NewsLabelModel",
    "NewsMarkModel",
    "NewsFeedModel",
    "RecipeModel",
    "RecipeImageModel",
    "IngredientImageModel",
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
    "SQLAlchemyNewsRepository",
    "SQLAlchemyRecipeRepository",
    "SQLAlchemyChatImageStore",
]
