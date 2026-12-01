"""Phase 1 最小 FastAPI 应用。

这里只提供两类「真实」信息：
1. /health —— 进程是否存活；可选地真实连接 DB / Redis 并如实报告结果。
2. /api/status —— 当前仓库所处的阶段与配置开关状态。

不包含任何假行情、假 AI 投票、假成交或伪造的依赖就绪状态。
"""

from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.free_research import router as free_research_router
from backend.app.api.llm import router as llm_router
from backend.app.api.market import router as market_router
from backend.app.api.routes import router as api_router
from backend.app.config import Settings, get_settings

app = FastAPI(
    title="Nightbrew AI Trading Terminal API",
    version="0.1.0",
    description="Phase 1 骨架：仅提供健康检查与阶段状态，业务逻辑在 Phase 2-6 实现。",
)

app.include_router(api_router)
app.include_router(free_research_router)
app.include_router(market_router)
app.include_router(llm_router)

# 允许前端开发服务器跨域访问；允许来源来自 .env，不使用通配符。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in get_settings().cors_origins.split(",") if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    # X-Role 是本地回环环境的角色来源（见 backend/app/api/__init__.py），
    # 不带此头浏览器预检会失败，导致 Kill Switch 等端点无法调用。
    # 注意：这不是真实身份认证，公网暴露前必须接入正式身份体系。
    allow_headers=["Authorization", "Content-Type", "X-Role"],
)


def _check_database(settings: Settings) -> str:
    """真实执行一次 SELECT 1；失败只返回异常类型，不泄露连接串或密码。"""
    try:
        from sqlalchemy import create_engine, text

        engine = create_engine(
            settings.sqlalchemy_url,
            connect_args={"connect_timeout": settings.dependency_check_timeout_seconds},
            pool_pre_ping=True,
        )
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        finally:
            engine.dispose()
        return "connected"
    except Exception as exc:  # noqa: BLE001 - 健康检查必须吞掉所有异常并如实报告
        return f"unavailable: {type(exc).__name__}"


def _check_redis(settings: Settings) -> str:
    """真实执行 PING；失败只返回异常类型，不泄露密码。"""
    try:
        import redis

        client = redis.Redis.from_url(
            settings.redis_connection_url,
            socket_timeout=settings.dependency_check_timeout_seconds,
            socket_connect_timeout=settings.dependency_check_timeout_seconds,
        )
        return "connected" if client.ping() else "unavailable"
    except Exception as exc:  # noqa: BLE001 - 同上
        return f"unavailable: {type(exc).__name__}"


# /api/health 别名：前端存在 app/health/page.tsx 页面路由，Next 的页面路由优先于 rewrite，
# 浏览器请求 /health 会拿到页面 HTML 而非本接口；GUI 统一改用 /api/health 经 /api/* 代理到达此处。
@app.get("/health")
@app.get("/api/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> JSONResponse:
    """进程健康检查。

    默认 HEALTH_CHECK_DEPENDENCIES=false：只声明进程存活，不猜测外部服务状态。
    开启后真实探测 DB/Redis，任一不可用即返回 503（如实反映降级状态）。
    """
    checks: dict[str, str] = {
        "application": "alive",
        "database": "not_checked",
        "redis": "not_checked",
    }

    if settings.health_check_dependencies:
        checks["database"] = _check_database(settings)
        checks["redis"] = _check_redis(settings)
        healthy = all(value == "connected" for value in (checks["database"], checks["redis"]))
        return JSONResponse(
            status_code=200 if healthy else 503,
            content={"status": "ok" if healthy else "degraded", "checks": checks},
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "checks": checks,
            "note": "依赖检查默认关闭；设置 HEALTH_CHECK_DEPENDENCIES=true 后执行真实探测。",
        },
    )


@app.get("/api/status")
def api_status(settings: Annotated[Settings, Depends(get_settings)]) -> dict:
    """返回当前阶段信息。不返回任何密钥，也不宣称未实现的能力已就绪。"""
    return {
        "project": "Nightbrew AI Trading Terminal",
        "phase": settings.phase,
        "stage": settings.stage,
        "version": app.version,
        "configuration": {
            "ai_mode": settings.ai_mode,
            "model_provider": settings.model_provider,
            "paper_trading_enabled": settings.paper_trading_enabled,
            "live_trading_enabled": settings.live_trading_enabled,
            "exchange_api_can_withdraw": settings.exchange_api_can_withdraw,
            "health_check_dependencies": settings.health_check_dependencies,
        },
        "available_endpoints": [
            "/health",
            "/api/status",
            "/docs",
            "/openapi.json",
            "/api/research/free/agents",
            "/api/research/free/run",
            "/api/research/free/status/{session_id}",
            "/api/research/free/sessions",
            "/api/research/free/archive",
            "/api/market/sources",
            "/api/market/tickers",
            "/api/market/candles",
        ],
        "not_yet_implemented": [
            # REST 轮询行情已实现（/api/market/*，走 CCXT 公开端点）；
            # 推送式实时流尚未实现，两者不能混为一谈。
            "websocket streaming market data",
            "hybrid paid-AI research mode",
            "strategy engine",
            "decision and risk engine",
            "demo and live trading",
            "backtesting",
        ],
    }
