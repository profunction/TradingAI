"""集中配置：所有参数来自环境变量或项目根目录的 .env 文件。

安全约定：
- 任何密钥都不写默认值，留空即代表该能力未配置 / 保持关闭。
- Live 真实交易与自动充值默认关闭，只有用户可以显式开启。
- 本模块不打印、不记录任何密钥内容。
"""

from functools import lru_cache
from urllib.parse import quote_plus

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用设置。字段名与 .env.example 中的键名一一对应（大小写不敏感）。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- 应用基础 ----------
    app_name: str = "Nightbrew AI Trading Terminal"
    environment: str = "development"
    log_level: str = "INFO"
    phase: int = 1
    stage: str = "skeleton"
    cors_origins: str = "http://localhost:3000"

    # ---------- 数据库 / TimescaleDB ----------
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "nightbrew"
    postgres_user: str = "nightbrew"
    postgres_password: str = ""
    database_url: str = ""
    timescale_enabled: bool = True

    # ---------- Redis ----------
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str = ""
    # 统一连接变量：优先使用 REDIS_URL；将来切换 Valkey 时沿用同一变量名。
    # 镜像固定为 redis:7.2-alpine（BSD-3），禁止升级到 8.x（三许可模式）。
    redis_url: str = ""

    # ---------- 健康检查 ----------
    health_check_dependencies: bool = False
    dependency_check_timeout_seconds: float = 0.5

    # ---------- 交易所 API（Phase 6） ----------
    exchange_id: str = "okx"
    exchange_api_key: str = ""
    exchange_api_secret: str = ""
    exchange_api_passphrase: str = ""
    exchange_api_can_withdraw: bool = Field(
        default=False,
        description="必须恒为 false；任何情况下都不允许提现权限，AI 不得修改此值。",
    )

    # ---------- 付费 AI（Phase 3） ----------
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    google_api_key: str = ""
    deepseek_api_key: str = ""
    qwen_api_key: str = ""

    # ---------- 本地免费 AI（Phase 2） ----------
    ollama_base_url: str = "http://localhost:11434"

    # ---------- 模式开关 ----------
    ai_mode: str = "free"
    # 模型提供方开关：ollama（免费）| litellm（付费），由用户配置，不硬编码。
    model_provider: str = "ollama"
    paper_trading_enabled: bool = True
    live_trading_enabled: bool = Field(
        default=False,
        description="Live 真实资金默认锁定；仅允许用户显式授权后开启。",
    )

    # ---------- 预算控制（Phase 3，币种 SGD） ----------
    budget_monthly_sgd: float = 15.0
    budget_daily_sgd: float = 0.50
    budget_per_meeting_sgd: float = 0.10
    max_paid_meetings_per_day: int = 5
    max_debate_rounds: int = 3
    budget_alert_threshold: float = 0.80
    auto_topup_enabled: bool = False

    # ---------- Langfuse（可选） ----------
    langfuse_enabled: bool = False
    langfuse_host: str = "http://localhost:3000"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    @property
    def sqlalchemy_url(self) -> str:
        """生成 SQLAlchemy 连接串；不对外暴露，避免日志泄露密码。"""
        if self.database_url:
            return self.database_url
        password = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_connection_url(self) -> str:
        """生成 Redis 连接串；统一走 REDIS_URL，便于日后切 Valkey。"""
        if self.redis_url:
            return self.redis_url
        password = quote_plus(self.redis_password) if self.redis_password else ""
        credentials = f":{password}@" if password else ""
        return f"redis://{credentials}{self.redis_host}:{self.redis_port}/{self.redis_db}"


@lru_cache
def ensure_dotenv_loaded() -> bool:
    """把项目根 .env 注入 os.environ，供非 Settings 字段读取。

    10 个模型 ID 变量与 5 个付费槽位不是 Settings 字段（extra="ignore"），
    由 local_adapter / cloud_adapter 直接读 os.environ。若不显式 load_dotenv，
    用户填好的 .env 对这些读取方完全不可见，Free Mode 会误报「未配置本地模型名」。
    override=False：进程已有的真实环境变量优先，绝不被 .env 覆盖。
    """
    return load_dotenv(dotenv_path=".env", override=False)


@lru_cache
def get_settings() -> Settings:
    """返回进程内唯一的配置实例；同时确保 .env 已进入 os.environ。"""
    ensure_dotenv_loaded()
    return Settings()
