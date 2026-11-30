"""Phase 1 健康检查与阶段状态的真实单元测试。

所有断言都基于应用实际返回，不注入任何伪造的行情、AI 投票或成交数据。
"""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from backend.app.config import Settings, get_settings
from backend.app.main import app


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """固定配置为安全默认值，避免开发者本机 .env 影响测试结果。"""

    def override_settings() -> Settings:
        return Settings(live_trading_enabled=False, health_check_dependencies=False)

    app.dependency_overrides[get_settings] = override_settings
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def test_health_reports_live_process(client: TestClient) -> None:
    """默认模式下 /health 只报告真实可确认的进程存活，不猜测依赖状态。"""
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["application"] == "alive"
    assert body["checks"]["database"] == "not_checked"
    assert body["checks"]["redis"] == "not_checked"


def test_health_reports_real_dependency_state_when_enabled(client: TestClient) -> None:
    """开启依赖检查后，DB/Redis 状态来自真实连接尝试，而非预设值。"""

    def enabled_settings() -> Settings:
        return Settings(health_check_dependencies=True, dependency_check_timeout_seconds=0.5)

    app.dependency_overrides[get_settings] = enabled_settings

    response = client.get("/health")

    assert response.status_code in (200, 503)
    body = response.json()
    assert body["status"] in ("ok", "degraded")
    assert body["checks"]["database"].startswith(("connected", "unavailable"))
    assert body["checks"]["redis"].startswith(("connected", "unavailable"))


def test_api_status_reports_phase1_and_safe_defaults(client: TestClient) -> None:
    """阶段状态如实反映骨架身份、Live 锁定，且不泄露任何密钥。"""
    response = client.get("/api/status")

    assert response.status_code == 200
    body = response.json()
    assert body["phase"] == 1
    assert body["stage"] == "skeleton"
    assert body["configuration"]["live_trading_enabled"] is False
    assert body["configuration"]["exchange_api_can_withdraw"] is False
    # REST 轮询行情已由 /api/market/* 实现，仍未实现的是推送式实时流，
    # 两者不能混为一谈，因此这里断言的是更精确的 websocket 措辞。
    assert "websocket streaming market data" in body["not_yet_implemented"]
    assert body["configuration"]["live_trading_enabled"] is False
    assert "api_key" not in response.text.lower()
