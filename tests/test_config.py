"""配置层单测：验证安全默认值与统一连接变量（不读取本机 .env）。"""

from backend.app.config import Settings


def test_safe_defaults() -> None:
    """Live 锁定、禁止提现、禁止自动充值、免费模式与预算默认值必须成立。"""
    settings = Settings(_env_file=None)

    assert settings.live_trading_enabled is False
    assert settings.exchange_api_can_withdraw is False
    assert settings.auto_topup_enabled is False
    assert settings.ai_mode == "free"
    assert settings.model_provider == "ollama"
    assert settings.budget_monthly_sgd == 15.0
    assert settings.budget_daily_sgd == 0.50
    assert settings.budget_per_meeting_sgd == 0.10


def test_redis_url_takes_precedence() -> None:
    """统一 REDIS_URL 优先于分项配置，便于日后切 Valkey。"""
    settings = Settings(_env_file=None, redis_url="redis://localhost:6379/2")
    assert settings.redis_connection_url == "redis://localhost:6379/2"


def test_redis_url_falls_back_to_parts() -> None:
    """未配置 REDIS_URL 时由 HOST/PORT/DB 拼接，空密码不出现在连接串中。"""
    settings = Settings(_env_file=None, redis_host="cache", redis_port=6380, redis_db=3)

    assert settings.redis_connection_url == "redis://cache:6380/3"
    assert "@" not in settings.redis_connection_url
