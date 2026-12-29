"""Application configuration using Pydantic Settings."""

from functools import lru_cache
from typing import TYPE_CHECKING

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from agent_system.domain.utils.encryption import APIKeyEncryption



class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # OpenAI Configuration (optional - users provide their own keys via Settings)
    openai_api_key: str | None = Field(default=None, description="System-wide OpenAI API key (optional - users provide their own)")

    # Neo4j Configuration
    neo4j_uri: str = Field(default="bolt://localhost:7687", description="Neo4j connection URI")
    neo4j_user: str = Field(default="neo4j", description="Neo4j username")
    neo4j_password: str = Field(default="password", description="Neo4j password")

    # Database Configuration
    database_url: str = Field(
        default="sqlite+aiosqlite:///./agent_system.db",
        description="SQLAlchemy database URL",
    )

    # Application Configuration
    debug: bool = Field(default=False, description="Enable debug mode")
    secret_key: str = Field(
        default="change-me-in-production",
        description="Secret key for JWT tokens",
    )

    app_env: str = Field(
        default="development",
        description="'production' makes a weak SECRET_KEY fatal at startup (also implied when running in Kubernetes)",
    )

    log_format: str = Field(
        default="auto",
        description="'json', 'text', or 'auto' (JSON when deployed, readable text on a laptop)",
    )

    otel_exporter_otlp_endpoint: str | None = Field(
        default=None,
        description="OTLP/HTTP endpoint of an OpenTelemetry Collector, e.g. http://otel-collector:4318. Unset = no export",
    )

    # LangSmith trace export (adapters/outbound/telemetry/otel.py). Off unless a key is set.
    langsmith_api_key: str | None = Field(
        default=None,
        description="LangSmith API key. Unset = nothing is sent to LangSmith",
    )
    langsmith_project: str = Field(default="agent-app", description="LangSmith project the traces are filed under")
    langsmith_endpoint: str = Field(
        default="https://api.smith.langchain.com",
        description="LangSmith API base URL (the EU and self-hosted instances have their own)",
    )
    langsmith_export_for: str = Field(
        default="superusers",
        description=(
            "Whose agent runs are sent to LangSmith: 'superusers' (admins' own requests only) or 'all'. "
            "The traces carry prompts, answers and tool results, so 'all' sends every user's conversations "
            "to an outside service"
        ),
    )

    cors_allow_origins: str = Field(
        default="",
        description=(
            "Comma-separated origins allowed to call the API from a browser. Empty: none when deployed "
            "(the frontend is served from the same origin, so CORS is not needed), the Vite dev server locally"
        ),
    )
    enable_api_docs: bool | None = Field(
        default=None,
        description="Serve /docs, /redoc and /openapi.json. Default: on locally, off when deployed",
    )

    # API Configuration
    api_host: str = Field(default="0.0.0.0", description="API host")
    api_port: int = Field(default=8000, description="API port")

    # Agent Configuration
    default_model: str = Field(
        default="openai:gpt-6-astra",
        description="Default LLM model (chat, research lanes, synthesis, writing)",
    )
    fallback_model: str = Field(
        default="openai:gpt-5.6-luna",
        description="Cheap/fast model for intent, extraction, ranking and other structured steps",
    )

    # Deep Research
    tts_model: str = Field(default="gpt-4o-mini-tts", description="OpenAI text-to-speech model for report narration")
    tts_voice: str = Field(default="marin", description="TTS voice")
    semantic_scholar_api_key: str | None = Field(default=None, description="Optional: raises Semantic Scholar rate limits")
    github_token: str | None = Field(default=None, description="Optional: raises GitHub search rate limits")
    max_tokens: int = Field(default=4096, description="Maximum tokens for LLM responses")
    temperature: float = Field(default=0.7, description="LLM temperature")

    # LLM request limits (the SDK default is 600 s x 3 attempts)
    llm_request_timeout_s: float = Field(default=120, description="Per-request timeout for chat-path LLM calls")
    research_request_timeout_s: float = Field(default=600, description="Per-request timeout for Deep Research LLM calls")
    llm_max_retries: int = Field(default=1, description="Retries after a failed/timed-out LLM request")

    # Chat engine: "fsm" is the node workflow in adapters/outbound/fsm; "loop" is the single
    # tool loop in adapters/outbound/llm/chat_agent.py. Group chats always use the FSM.
    chat_engine: str = Field(default="fsm", description='Chat engine for 1:1 chats: "fsm" or "loop"')
    chat_loop_max_requests: int = Field(default=8, description="Hard cap on model calls per chat turn (loop engine)")
    chat_loop_timeout_s: float = Field(default=120, description="Wall-clock limit for one chat turn (loop engine)")

    # How much of a conversation the model is shown, in estimated tokens (llm/history.py). The most
    # recent messages that fit are sent; the model is told how many earlier ones are out of view.
    chat_history_tokens: int = Field(default=16000, description="History budget for a chat turn, both engines")
    chat_history_message_tokens: int = Field(default=3000, description="One message is cut to this before it counts")
    journal_history_tokens: int = Field(default=8000, description="History budget for the journal's side conversation")

    # Recipes mode
    recipe_pitch_model: str | None = Field(default=None, description="Model for recipe pitches (defaults to default_model)")
    recipe_image_model: str = Field(default="gpt-image-2.5-flare", description="OpenAI image model for dish pictures")
    recipe_image_quality: str = Field(default="medium", description="Dish picture quality: low, medium or high (cost rises steeply)")
    recipe_images_per_day: int = Field(default=20, description="Dish pictures one user may generate per 24 hours; 0 turns generation off")
    recipe_photo_contact: str | None = Field(
        default="https://agent.macdonml.com",
        description="Contact URL or email sent to Wikimedia in the User-Agent for ingredient photos (the same "
                    "address the page reader gives); set it to your own, or to an empty value to make no photo lookups",
    )

    # News feed
    news_refresh_hours: float = Field(default=3, description="Feeds are read again when the news is opened and they are this old; 0 turns reading off")
    news_label_model: str | None = Field(default=None, description="Model that labels news stories by topic and tone (defaults to fallback_model)")

    # Hard limits on any chat or group turn, whichever engine runs it (including post-reply memory work)
    chat_turn_timeout_s: float = Field(default=240, description="Wall-clock limit for one whole turn")
    chat_turn_max_llm_calls: int = Field(default=30, description="Model calls allowed in one turn (FSM: checked between nodes)")

    # Deep Research limits
    research_lane_timeout_s: float = Field(default=900, description="Wall-clock limit for one research lane")
    research_job_timeout_s: float = Field(default=2700, description="Wall-clock limit for a whole research job")
    research_max_concurrent_jobs: int = Field(default=2, description="Research jobs running at once; others wait their turn")

    # Graph explorer agent (Knowledge Graph > Ask)
    graph_agent_model: str | None = Field(default=None, description="Model for the graph explorer agent (defaults to default_model)")
    graph_agent_max_requests: int = Field(default=8, description="Hard cap on model calls per graph question")
    graph_agent_timeout_s: float = Field(default=90, description="Wall-clock limit for one graph question")

    # Web reading for the chat agent
    web_read_pages: int = Field(default=3, description="How many top web_search results to open and read")
    serpapi_api_key: str | None = Field(default=None, description="Optional: paid web search, used only when the free engines return nothing")
    serpapi_monthly_cap: int = Field(default=50, description="Most paid web searches chat may use in a calendar month (UTC); 0 turns it off")
    web_js_render: bool = Field(default=True, description="Render JavaScript pages in headless Chromium when Playwright is installed")
    chat_images: bool = Field(default=True, description="Let loop-engine chat replies show images from the web pages they read")

    # Cost accounting: JSON map of model name -> USD per 1M tokens, e.g.
    # {"gpt-6-astra": {"input": 10, "cached_input": 1, "output": 50}}.
    # Wins over genai-prices and over the built-in list prices in telemetry/trace.py; a model
    # none of the three knows reports cost as null.
    model_pricing_json: str = Field(default="{}", description="Per-model token prices (USD / 1M tokens)")

    # Evals
    eval_openai_api_key: str | None = Field(default=None, description="OpenAI key used by eval runs (system under test + OpenAI judge)")
    eval_judge_model: str = Field(default="openai:gpt-6-astra", description="Model for the OpenAI judge")
    # Alerts over recent chat turns (GET /health/alerts; application/services/alerts.py)
    alert_failed_turns_min: int = Field(default=3, description="Failed turns in the last hour needed before alerting")
    alert_failed_share: float = Field(default=0.3, description="...and the share of turns they must make up")
    alert_p95_ms: float = Field(default=120_000, description="Alert when p95 turn time over the last hour exceeds this")
    alert_spend_hour_usd: float = Field(default=5.0, description="Alert when model spend in the last hour exceeds this; 0 = off")
    alert_spend_day_usd: float = Field(default=20.0, description="Alert when model spend in the last 24 hours exceeds this; 0 = off")

    eval_max_cost_usd: float = Field(
        default=5.0, description="Spend cap for one eval run (system + judge), in USD; the run stops when it is reached. 0 = no cap",
    )
    jev_base_url: str | None = Field(default=None, description="OpenAI-compatible base URL for the Jev judge")
    jev_api_key: str | None = Field(default=None, description="API key for the Jev judge endpoint")
    jev_model: str = Field(default="jev", description="Model id served at jev_base_url")

    # Google Calendar Configuration
    google_client_id: str | None = Field(default=None, description="Google OAuth Client ID")
    google_client_secret: str | None = Field(default=None, description="Google OAuth Client Secret")
    google_redirect_uri: str = Field(
        default="http://localhost:8000/api/calendar/callback",
        description="Google OAuth redirect URI",
    )


MIN_SECRET_KEY_CHARS = 32
_PLACEHOLDER_SECRET_KEYS = {
    "change-me-in-production",
    "your-secret-key-for-jwt-min-32-chars",  # the value in .env.example
}


def secret_key_problem(secret_key: str) -> str | None:
    """Why this SECRET_KEY must not be used for real, or None when it is fine.

    The key signs every login token and encrypts stored API keys, so anyone
    who knows it can sign in as any user. A value published in the repository
    is known to everyone.
    """
    if secret_key in _PLACEHOLDER_SECRET_KEYS:
        return "SECRET_KEY is a placeholder value that is published in the repository"
    if len(secret_key) < MIN_SECRET_KEY_CHARS:
        return f"SECRET_KEY is shorter than {MIN_SECRET_KEY_CHARS} characters"
    return None


@lru_cache
def get_settings() -> Settings:
    """Get cached application settings."""
    return Settings()


def get_api_key_encryption() -> "APIKeyEncryption":
    """The encryption for stored API keys and calendar tokens, keyed with SECRET_KEY.

    This lives here, not in the domain, because it is the step that reads configuration.
    The class it returns (`domain/utils/encryption.py`) knows nothing about settings.
    """
    from agent_system.domain.utils.encryption import APIKeyEncryption

    return APIKeyEncryption(get_settings().secret_key)
