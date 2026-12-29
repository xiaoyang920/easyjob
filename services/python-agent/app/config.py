"""
配置管理
对应 Java: application.yml + @Value 注入
"""
import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal
from urllib.parse import quote
from pathlib import Path
from dotenv import load_dotenv
from app.services.traced_chat_model import TracedChatOpenAI

_env_dir = Path(__file__).resolve().parent.parent
# Local runtime overrides stay outside the legacy tracked .env. Explicit process
# environment variables retain priority because load_dotenv does not override them.
load_dotenv(_env_dir / ".env.runtime.local")
load_dotenv(_env_dir / ".env")


class Settings:
    AGENT_SNOWFLAKE_WORKER_ID: int = int(os.getenv("AGENT_SNOWFLAKE_WORKER_ID", "2"))
    BROWSER_EXTENSION_ID: str = os.getenv("BROWSER_EXTENSION_ID", "")
    BROWSER_VISION_URL: str = os.getenv("BROWSER_VISION_URL", "")
    BROWSER_VISION_MODEL: str = os.getenv("BROWSER_VISION_MODEL", "")
    BROWSER_VISION_API_KEY: str = os.getenv("BROWSER_VISION_API_KEY", "")
    AGENT_SERVICE_KEY: str = os.getenv("AGENT_SERVICE_KEY", "")
    AUTH_DELEGATION_ENABLED: bool = os.getenv("AUTH_DELEGATION_ENABLED", "false").lower() == "true"
    BLOG_DELEGATION_PUBLIC_KEY_FILE: str = os.getenv("BLOG_DELEGATION_PUBLIC_KEY_FILE", "")
    GATEWAY_IDENTITY_PUBLIC_KEY_FILE: str = os.getenv("GATEWAY_IDENTITY_PUBLIC_KEY_FILE", "")
    AUTH_SERVICE_BASE_URL: str = os.getenv("AUTH_SERVICE_BASE_URL", "http://127.0.0.1:8081")
    AUTH_SERVICE_CHECK_KEY: str = os.getenv("AUTH_SERVICE_CHECK_KEY", "")
    JAVA_AGENT_URL: str = os.getenv("JAVA_AGENT_URL", "http://localhost:8080")
    INTERNAL_TRANSPORT: str = os.getenv("AGENT_INTERNAL_TRANSPORT", "triple").strip().lower()
    AGENT_RPC_ENABLED: bool = os.getenv("AGENT_RPC_ENABLED", "true").lower() in ("true", "1", "yes")
    AGENT_RPC_BIND: str = os.getenv("AGENT_RPC_BIND", "127.0.0.1:50051")
    BLOG_RPC_TARGET: str = os.getenv("BLOG_RPC_TARGET", "127.0.0.1:20881")
    RUN_TIMEOUT_SECONDS: int = int(os.getenv("AGENT_RUN_TIMEOUT_SECONDS", "300"))
    EXECUTOR_HEARTBEAT_SECONDS: int = 10
    EXECUTOR_LEASE_SECONDS: int = 45
    EXECUTION_GLOBAL_LIMIT: int = max(1, int(os.getenv("AGENT_EXECUTION_GLOBAL_LIMIT", "8")))
    EXECUTION_USER_LIMIT: int = max(1, int(os.getenv("AGENT_EXECUTION_USER_LIMIT", "2")))
    EXECUTION_QUEUE_LIMIT: int = max(0, int(os.getenv("AGENT_EXECUTION_QUEUE_LIMIT", "16")))
    EXECUTION_WAIT_SECONDS: int = max(1, int(os.getenv("AGENT_EXECUTION_WAIT_SECONDS", "10")))
    RUN_TOTAL_TOKEN_BUDGET: int = max(16384, int(os.getenv("AGENT_RUN_TOTAL_TOKEN_BUDGET", "524288")))
    STREAM_RETENTION_DAYS: int = max(1, int(os.getenv("AGENT_STREAM_RETENTION_DAYS", "7")))
    CHECKPOINT_SUCCESS_RETENTION_DAYS: int = max(1, int(os.getenv('AGENT_CHECKPOINT_SUCCESS_RETENTION_DAYS', '1')))
    CHECKPOINT_RETENTION_DAYS: int = max(1, int(os.getenv('AGENT_CHECKPOINT_FAILURE_RETENTION_DAYS',
                                                       os.getenv('AGENT_CHECKPOINT_RETENTION_DAYS', '7'))))
    MAIN_MAX_ROUNDS: int = max(1, min(20, int(os.getenv("AGENT_MAIN_MAX_ROUNDS", "8"))))
    AGENT_MAIN_LOOP_MODE: str = os.getenv("AGENT_MAIN_LOOP_MODE", "native_stream").strip().lower()
    AGENT_NATIVE_SEMANTIC_REVIEW: bool = os.getenv('AGENT_NATIVE_SEMANTIC_REVIEW', 'false').strip().lower() in ('true', '1', 'yes')
    MAIN_MAX_TASKS: int = max(1, min(32, int(os.getenv("AGENT_MAIN_MAX_TASKS", "8"))))
    BROWSER_MAX_STEPS: int = max(1, min(32, int(os.getenv("AGENT_BROWSER_MAX_STEPS", "24"))))
    # Character limits are secondary protection; token limits govern model calls.
    MAIN_CONTEXT_MAX_CHARS: int = max(8000, int(os.getenv("AGENT_MAIN_CONTEXT_MAX_CHARS", "1048576")))
    MAIN_OUTPUT_MAX_CHARS: int = max(1000, int(os.getenv("AGENT_MAIN_OUTPUT_MAX_CHARS", "65536")))
    TASK_RESULT_MAX_CHARS: int = max(1000, int(os.getenv("AGENT_TASK_RESULT_MAX_CHARS", "131072")))
    DEPENDENCY_MAX_CHARS: int = max(1000, int(os.getenv("AGENT_DEPENDENCY_MAX_CHARS", "524288")))
    # Application budgets, deliberately below the provider's maximum context.
    MAIN_CONTEXT_MAX_TOKENS: int = max(4096, int(os.getenv("AGENT_MAIN_CONTEXT_MAX_TOKENS", "262144")))
    MAIN_OUTPUT_MAX_TOKENS: int = max(256, int(os.getenv("AGENT_MAIN_OUTPUT_MAX_TOKENS", "8192")))
    WORKER_OUTPUT_MAX_TOKENS: int = max(256, int(os.getenv("AGENT_WORKER_OUTPUT_MAX_TOKENS", "16384")))
    CONTEXT_SAFETY_TOKENS: int = max(256, int(os.getenv("AGENT_CONTEXT_SAFETY_TOKENS", "8192")))
    CONTEXT_COMPACT_TRIGGER_TOKENS: int = max(1024, int(os.getenv("AGENT_CONTEXT_COMPACT_TRIGGER_TOKENS", "196608")))
    CONTEXT_COMPACT_TARGET_TOKENS: int = max(512, int(os.getenv("AGENT_CONTEXT_COMPACT_TARGET_TOKENS", "65536")))
    CONTEXT_COMPACT_MIN_SAVING_TOKENS: int = max(1, int(os.getenv("AGENT_CONTEXT_COMPACT_MIN_SAVING_TOKENS", "4096")))
    AUXILIARY_HISTORY_MAX_TOKENS: int = max(512, int(os.getenv("AGENT_AUXILIARY_HISTORY_MAX_TOKENS", "32768")))
    HISTORY_RECENT_TOKENS: int = max(256, int(os.getenv("AGENT_HISTORY_RECENT_TOKENS", "24576")))
    CONTEXT_TOOL_INLINE_TOKENS: int = max(1024, int(os.getenv('AGENT_CONTEXT_TOOL_INLINE_TOKENS', '32768')))
    CONTEXT_TOOL_ADAPTIVE_INLINE: bool = os.getenv('AGENT_CONTEXT_TOOL_ADAPTIVE_INLINE', 'true').lower() in ('true', '1', 'yes')
    CONTEXT_RESULT_ACCESS_ENABLED: bool = os.getenv('AGENT_CONTEXT_RESULT_ACCESS_ENABLED', 'true').lower() in ('true', '1', 'yes')
    CONTEXT_RESULT_SUMMARY_ENABLED: bool = os.getenv('AGENT_CONTEXT_RESULT_SUMMARY_ENABLED', 'false').lower() in ('true', '1', 'yes')
    CONTEXT_RESULT_SUMMARY_MODE: str = os.getenv('AGENT_CONTEXT_RESULT_SUMMARY_MODE', 'summary').lower()
    CONTEXT_RESULT_SMALL_TOKENS: int = max(512, int(os.getenv('AGENT_CONTEXT_RESULT_SMALL_TOKENS', '8192')))
    CONTEXT_BUILD_CACHE_ENABLED: bool = os.getenv('AGENT_CONTEXT_BUILD_CACHE_ENABLED', 'true').lower() in ('true', '1', 'yes')
    CONTEXT_RESULT_PREFETCH_ENABLED: bool = os.getenv('AGENT_CONTEXT_RESULT_PREFETCH_ENABLED', 'false').lower() in ('true', '1', 'yes')
    CONTEXT_READ_MAX_CALLS: int = max(1, min(12, int(os.getenv('AGENT_CONTEXT_READ_MAX_CALLS', '6'))))
    HISTORY_LOAD_MAX_TOKENS: int = max(1024, int(os.getenv('AGENT_HISTORY_LOAD_MAX_TOKENS', '196608')))
    ARTICLE_CONTEXT_MAX_TOKENS: int = max(256, min(32768, int(os.getenv("AGENT_ARTICLE_CONTEXT_MAX_TOKENS", "32768"))))
    SUMMARY_MAX_TOKENS: int = max(128, int(os.getenv("AGENT_SUMMARY_MAX_TOKENS", "4096")))
    SUMMARY_INPUT_MAX_TOKENS: int = max(1024, int(os.getenv("AGENT_SUMMARY_INPUT_MAX_TOKENS", "262144")))
    SUMMARY_MAX_CALLS: int = max(1, min(16, int(os.getenv("AGENT_SUMMARY_MAX_CALLS", "8"))))
    SUMMARY_TIMEOUT_SECONDS: int = max(1, int(os.getenv("AGENT_SUMMARY_TIMEOUT_SECONDS", "45")))
    SUBAGENT_CONCURRENCY: int = max(1, min(8, int(os.getenv("AGENT_SUBAGENT_CONCURRENCY", "3"))))
    RETRIEVAL_CONCURRENCY: int = max(1, min(8, int(os.getenv("AGENT_RETRIEVAL_CONCURRENCY", "4"))))
    RETRIEVAL_TIMEOUT_SECONDS: int = max(1, int(os.getenv("AGENT_RETRIEVAL_TIMEOUT_SECONDS", "30")))
    GROUNDING_TIMEOUT_SECONDS: int = max(1, min(60, int(os.getenv('AGENT_GROUNDING_TIMEOUT_SECONDS', '25'))))
    DRAFT_GROUNDING_TIMEOUT_SECONDS: int = max(1, min(90, int(os.getenv(
        'AGENT_DRAFT_GROUNDING_TIMEOUT_SECONDS', str(max(55, GROUNDING_TIMEOUT_SECONDS))))))
    GROUNDING_OUTPUT_MAX_TOKENS: int = max(1024, min(16384, int(os.getenv('AGENT_GROUNDING_OUTPUT_MAX_TOKENS', '4096'))))
    MEMORY_INPUT_MAX_TOKENS: int = max(1024, int(os.getenv("AGENT_MEMORY_INPUT_MAX_TOKENS", "16384")))
    MEMORY_OUTPUT_MAX_TOKENS: int = max(256, int(os.getenv("AGENT_MEMORY_OUTPUT_MAX_TOKENS", "2048")))
    BACKGROUND_JOB_MAX_ATTEMPTS: int = max(1, min(20, int(os.getenv("AGENT_BACKGROUND_JOB_MAX_ATTEMPTS", "8"))))
    AGENT_WEB_SEARCH_ENABLED: bool = os.getenv("AGENT_WEB_SEARCH_ENABLED", "true").strip().lower() in ("true", "1", "yes")
    TOOL_CACHE_ENABLED: bool = os.getenv('AGENT_TOOL_CACHE_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    # These change the presentation of native tools, never the user's actual grants.
    TOOL_PILOT_USERS = frozenset(uid.strip() for uid in os.getenv('AGENT_TOOL_PILOT_USERS', '').split(',')
                                 if uid.strip().isdigit())
    RESULT_READ_MODE = os.getenv('AGENT_RESULT_READ_MODE', 'dual').strip().lower()
    TOOL_NAMESPACES_ENABLED = os.getenv('AGENT_TOOL_NAMESPACES_ENABLED', 'false').lower() in ('true', '1', 'yes')
    EDITOR_PATCH_ENABLED = os.getenv('AGENT_EDITOR_PATCH_ENABLED', 'false').lower() in ('true', '1', 'yes')
    DYNAMIC_TOOLS_ENABLED: bool = os.getenv('AGENT_DYNAMIC_TOOLS_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    PRIVATE_TOOLS_ENABLED: bool = os.getenv('AGENT_PRIVATE_TOOLS_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    ACCOUNT_WRITES_ENABLED: bool = os.getenv('AGENT_ACCOUNT_WRITES_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    FAVORITES_ENABLED: bool = os.getenv('AGENT_FAVORITES_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    ORDERS_ENABLED: bool = os.getenv('AGENT_ORDERS_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    COINS_ENABLED: bool = os.getenv('AGENT_COINS_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    NOTIFICATIONS_ENABLED: bool = os.getenv('AGENT_NOTIFICATIONS_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    RABBITMQ_HOST: str = os.getenv('RABBITMQ_HOST', 'localhost')
    RABBITMQ_PORT: int = int(os.getenv('RABBITMQ_PORT', '5672'))
    RABBITMQ_USERNAME: str = os.getenv('RABBITMQ_USERNAME', 'guest')
    RABBITMQ_PASSWORD: str = os.getenv('RABBITMQ_PASSWORD', 'guest')
    RABBITMQ_VHOST: str = os.getenv('RABBITMQ_VHOST', '/')
    APPROVAL_TIMEOUT_SECONDS: int = int(os.getenv("AGENT_APPROVAL_TIMEOUT_SECONDS", "86400"))
    # DeepSeek API
    DEEPSEEK_RESPONSES_ENABLED: bool = os.getenv('AGENT_DEEPSEEK_RESPONSES_ENABLED', 'true').strip().lower() in ('true', '1', 'yes')
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "deepseek").strip().lower()
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen").strip()
    GEMINI_THINKING_LEVEL: str = os.getenv("GEMINI_THINKING_LEVEL", "LOW").strip().lower()
    GEMINI_NEON_ENABLED: bool = os.getenv("GEMINI_NEON_ENABLED", "false").strip().lower() in ("true", "1", "yes")

    @property
    def ACTIVE_LLM_MODEL(self) -> str:
        provider = active_llm_provider()
        if provider == "gemini-neon":
            return GEMINI_NEON_MODEL
        return self.GEMINI_MODEL if provider == "gemini" else self.DEEPSEEK_MODEL
    
    # DashScope (阿里云 Reranker)
    DASHSCOPE_API_KEY: str = os.getenv("DASHSCOPE_API_KEY", "")
    
    # Elasticsearch
    ES_HOST: str = os.getenv("ES_HOST", "localhost")
    ES_PORT: int = int(os.getenv("ES_PORT", "9200"))
    ES_USERNAME: str = os.getenv("ES_USERNAME", "")
    ES_PASSWORD: str = os.getenv("ES_PASSWORD", "")
    
    # Redis（会话缓存等，跟 Java 共用同一个）
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_DB: int = int(os.getenv("REDIS_DB", "0"))
    REDIS_PASSWORD: str = os.getenv("REDIS_PASSWORD")

    # Redis Stack（LangGraph Checkpoint 专用，需要 RediSearch 模块）
    REDIS_STACK_HOST: str = os.getenv("REDIS_STACK_HOST", "localhost")
    REDIS_STACK_PORT: int = int(os.getenv("REDIS_STACK_PORT", "6379"))
    REDIS_STACK_DB: int = int(os.getenv("REDIS_STACK_DB", "0"))
    REDIS_STACK_PASSWORD: str = os.getenv("REDIS_STACK_PASSWORD")
    
    # DeepSeek Search / Fetch 与模型共用 API Key，工具端点独立于聊天代理地址。
    DEEPSEEK_TOOLS_BASE_URL: str = os.getenv("DEEPSEEK_TOOLS_BASE_URL", "https://api.deepseek.com/v1")
    
    # RAG 参数
    COARSE_TOP_K: int = max(1, min(100, int(os.getenv("COARSE_TOP_K", "20"))))
    QUERY_VECTOR_CACHE_CAPACITY: int = max(0, min(4096, int(os.getenv("AGENT_QUERY_VECTOR_CACHE_CAPACITY", "512"))))
    QUERY_VECTOR_CACHE_TTL_SECONDS: int = max(1, int(os.getenv("AGENT_QUERY_VECTOR_CACHE_TTL_SECONDS", "600")))
    STREAM_COALESCE_MS: int = max(0, min(500, int(os.getenv("AGENT_STREAM_COALESCE_MS", "120"))))
    COARSE_SIMILARITY_THRESHOLD: float = 0.5
    RERANK_TOP_K: int = max(1, min(20, int(os.getenv("RERANK_TOP_K", "5"))))
    RELEVANCE_THRESHOLD: float = 0.3

    ZHIPUAI_API_KEY: str = os.getenv("ZHIPUAI_API_KEY", "")
    ZHIPU_EMBEDDING_MODEL: str = os.getenv("ZHIPU_EMBEDDING_MODEL", "embedding-3")
    ZHIPU_EMBEDDING_DIMENSIONS: int = int(os.getenv("ZHIPU_EMBEDDING_DIMENSIONS", "2048"))

    # 文件上传
    FILE_UPLOAD_PATH: str = os.getenv("FILE_UPLOAD_PATH", "E:/easyjob/uploads")
    FILE_BASE_URL: str = os.getenv("FILE_BASE_URL", "")  # 生产环境填公网域名

    # MySQL
    MYSQL_HOST: str = os.getenv("MYSQL_HOST", "localhost")
    MYSQL_PORT: int = int(os.getenv("MYSQL_PORT", "3306"))
    MYSQL_USER: str = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD: str = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DB: str = os.getenv("MYSQL_DB", "easyjob")
    MYSQL_UNIX_SOCKET: str = os.getenv("MYSQL_UNIX_SOCKET", "")
    AGENT_MYSQL_USER: str = os.getenv("AGENT_MYSQL_USER", "")
    AGENT_MYSQL_PASSWORD: str = os.getenv("AGENT_MYSQL_PASSWORD", "")

    AGENT_GITHUB_ISSUE_WRITE_ENABLED: bool = os.getenv('AGENT_GITHUB_ISSUE_WRITE_ENABLED', 'false').lower() == 'true'
    AGENT_GITHUB_CLIENT_ID: str = os.getenv('AGENT_GITHUB_CLIENT_ID', '')
    AGENT_GITHUB_CLIENT_SECRET: str = os.getenv('AGENT_GITHUB_CLIENT_SECRET', '')
    AGENT_GITHUB_CALLBACK_URL: str = os.getenv('AGENT_GITHUB_CALLBACK_URL', '')
    AGENT_GITHUB_MCP_URL: str = os.getenv('AGENT_GITHUB_MCP_URL', 'https://api.githubcopilot.com/mcp/readonly')
    AGENT_FEISHU_CLI_PATH: str = os.getenv('AGENT_FEISHU_CLI_PATH', '/usr/local/bin/lark-cli')
    AGENT_PLUGIN_KEYS_JSON: str = os.getenv('AGENT_PLUGIN_KEYS_JSON', '{}')
    AGENT_PLUGIN_ACTIVE_KEY: str = os.getenv('AGENT_PLUGIN_ACTIVE_KEY', '')
    MCP_SERVERS_JSON: str = os.getenv("MCP_SERVERS_JSON", "{}")
    @property
    def mysql_url(self) -> str:
        """databases 库用的连接字符串"""
        runtime=os.getenv('EASYJOB_AGENT_RUNTIME','false').lower()=='true'
        user=self.AGENT_MYSQL_USER if runtime and self.AGENT_MYSQL_USER else self.MYSQL_USER
        password=self.AGENT_MYSQL_PASSWORD if runtime and self.AGENT_MYSQL_USER else self.MYSQL_PASSWORD
        socket = f"&unix_socket={quote(self.MYSQL_UNIX_SOCKET, safe='')}" if self.MYSQL_UNIX_SOCKET else ""
        return (
            f"mysql+aiomysql://{user}:{password}"
            f"@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DB}"
            f"?charset=utf8mb4{socket}"
        )
settings = Settings()

ModelProvider = Literal['deepseek', 'gemini', 'gemini-neon']
GEMINI_PROVIDERS = ('gemini', 'gemini-neon')
GEMINI_NEON_MODEL = 'gemini-4-neon'
ThinkingLevel = Literal['low', 'medium', 'high', 'xhigh']
THINKING_LEVELS: tuple[ThinkingLevel, ...] = ('low', 'medium', 'high', 'xhigh')
_run_llm_provider: ContextVar[ModelProvider | None] = ContextVar('run_llm_provider', default=None)
_run_thinking_level: ContextVar[ThinkingLevel | None] = ContextVar('run_thinking_level', default=None)


def active_llm_provider():
    return _run_llm_provider.get() or settings.LLM_PROVIDER


def gemini_default_thinking_level(provider: str) -> str:
    return 'low' if provider == 'gemini-neon' else settings.GEMINI_THINKING_LEVEL


def active_thinking_level():
    return _run_thinking_level.get() or gemini_default_thinking_level(active_llm_provider())


@contextmanager
def use_llm_provider(provider: ModelProvider | None, thinking_level: ThinkingLevel | None = None):
    token = _run_llm_provider.set(provider)
    thinking_token = _run_thinking_level.set(thinking_level)
    try:
        yield
    finally:
        _run_thinking_level.reset(thinking_token)
        _run_llm_provider.reset(token)


def available_chat_models():
    models = {}
    if settings.DEEPSEEK_API_KEY and settings.DEEPSEEK_MODEL:
        models['deepseek'] = 'DeepSeek'
    if settings.GEMINI_API_KEY:
        try:
            from app.services import gemini_model
        except ImportError:
            pass
        else:
            if settings.GEMINI_MODEL and settings.GEMINI_THINKING_LEVEL in THINKING_LEVELS:
                labels = {'gemini-4-hydrogen': 'Gemini 4 Hydrogen', GEMINI_NEON_MODEL: 'Gemini 4 Neon'}
                models['gemini'] = labels.get(settings.GEMINI_MODEL, settings.GEMINI_MODEL)
            if settings.GEMINI_NEON_ENABLED:
                models['gemini-neon'] = 'Gemini 4 Neon'
    return models


def get_llm(temperature: float = 0.7, **kwargs):
    provider = active_llm_provider()
    if provider in GEMINI_PROVIDERS:
        if provider == 'gemini-neon' and not settings.GEMINI_NEON_ENABLED:
            raise ValueError("启用 Gemini 4 Neon 前请设置 GEMINI_NEON_ENABLED=true")
        if not settings.GEMINI_API_KEY:
            raise ValueError("启用 Gemini 前请配置 GEMINI_API_KEY")
        model = settings.ACTIVE_LLM_MODEL
        if not model:
            raise ValueError("GEMINI_MODEL 不能为空")
        thinking_level = active_thinking_level()
        if thinking_level not in THINKING_LEVELS:
            raise ValueError("GEMINI_THINKING_LEVEL 必须为 LOW、MEDIUM、HIGH 或 XHIGH")
        try:
            from app.services.gemini_model import TracedGemini
        except ModuleNotFoundError as error:
            if error.name in {"google", "google.genai", "langchain_google_genai"}:
                raise RuntimeError("启用 Gemini 前请安装 requirements-gemini.txt") from None
            raise
        kwargs.pop("extra_body", None)
        return TracedGemini(model=model, api_key=settings.GEMINI_API_KEY,
                            vertexai=False, thinking_level=thinking_level, **kwargs)
    if provider != "deepseek":
        raise ValueError("LLM_PROVIDER 必须为 deepseek、gemini 或 gemini-neon")
    # DeepSeek V4 系列的模型默认开启 thinking，会在多轮调用里要求回传 reasoning_content；
    # langchain-openai 当前版本不会自动保留 reasoning_content，所以显式关掉思考模式最稳
    extra_body = kwargs.pop("extra_body", {}) or {}
    if kwargs.get('use_responses_api'):
        kwargs.setdefault('reasoning', {'effort': 'none'})
    else:
        extra_body.setdefault("thinking", {"type": "disabled"})

    return TracedChatOpenAI(
        model=settings.DEEPSEEK_MODEL,
        api_key=settings.DEEPSEEK_API_KEY,
        base_url=settings.DEEPSEEK_BASE_URL,
        temperature=temperature,
        extra_body=extra_body,
        **kwargs,
    )
