"""Phase 6 API 端点 / 交易所桥的单测。

本机无 fastapi / httpx / pydantic 且禁止安装依赖：
- 权限判定、OMS 真实状态、交易所桥全部用标准库直接测（真实执行）；
- 需要 FastAPI TestClient 的端点测试在依赖缺失时明确 skip，不伪装为通过；
- 另外用静态检查锁定路由路径与 main.py 的 include_router。
"""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from backend.app.api import KILL_SWITCH_PERMISSION, authorize_kill_switch, require_view
from backend.app.decision.engine import (
    POLICY_VERSION,
    AccountType,
    DataGateResult,
    DecisionResult,
    DecisionStatus,
)
from backend.app.execution.exchange_bridge import ExchangeBridge, ExchangeConfig, ExchangeStatus
from backend.app.execution.oms import MarketQuote, OMS, OrderStatus
from backend.app.security.rbac import PermissionDenied, Role
from backend.app.strategies.adapter import Signal, SignalDirection

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)
SNAPSHOT = "SNP-20261130T100000000Z-FREE-0001"

try:  # 依赖缺失时跳过端点测试，不假装已验证
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover - 本机环境
    FASTAPI_AVAILABLE = False


def make_signal() -> Signal:
    return Signal(
        snapshot_id=SNAPSHOT,
        symbol="BTC/USDT",
        exchange="OKX",
        direction=SignalDirection.BUY,
        entry_zone=(Decimal("99"), Decimal("100")),
        stop_loss=Decimal("99"),
        take_profit=Decimal("103"),
        expected_net_return=Decimal("0.01"),
        data_timestamp=NOW,
        expires_at=NOW + timedelta(minutes=10),
        strategy_id="test",
    )


def make_decision() -> DecisionResult:
    return DecisionResult(
        status=DecisionStatus.BUY,
        reason="test-fixture",
        policy_version=POLICY_VERSION,
        approval_version="v1",
        evaluated_at=NOW,
        data_gate=DataGateResult.ALLOW,
    )


class PermissionTests(unittest.TestCase):
    def test_kill_switch_denies_viewer_and_ai(self) -> None:
        for role in (Role.VIEWER, Role.AI_AGENT, "unknown", "admin_or_anything_else"):
            with self.subTest(role=role):
                with self.assertRaises(PermissionDenied):
                    authorize_kill_switch(role)

    def test_kill_switch_allows_operator_and_admin(self) -> None:
        for role in (Role.OPERATOR, Role.ADMIN):
            with self.subTest(role=role):
                model = authorize_kill_switch(role)
                self.assertIn(model, ("kill_switch", "role_only_fallback"))
        if KILL_SWITCH_PERMISSION is not None:
            self.assertEqual(authorize_kill_switch(Role.OPERATOR), "kill_switch")
            self.assertEqual(authorize_kill_switch(Role.ADMIN), "kill_switch")

    def test_require_view_rejects_unknown_role(self) -> None:
        require_view(Role.VIEWER)
        with self.assertRaises(PermissionDenied):
            require_view("not-a-role")


class OMSStateTests(unittest.TestCase):
    def test_kill_switch_returns_real_cancel_counts_and_locks_live(self) -> None:
        oms = OMS()
        quote = MarketQuote(
            snapshot_id=SNAPSHOT, symbol="BTC/USDT", price=Decimal("100"),
            best_bid=Decimal("99.99"), best_ask=Decimal("100.01"),
            depth_qty=Decimal("0.5"),  # 部分成交，留下可撤销的活跃订单
            fee_bps=Decimal("10"), slippage_bps=Decimal("5"), is_valid=True,
        )
        order = oms.submit(make_decision(), make_signal(), AccountType.DEMO, quote, Decimal("1"))
        self.assertIs(order.status, OrderStatus.PARTIAL)
        counts = oms.kill_switch()
        self.assertEqual(counts, {"demo": 1, "live": 0})
        self.assertIs(oms.orders[order.client_order_id].status, OrderStatus.CANCELLED)
        self.assertFalse(oms.live.enabled)

    def test_status_reads_real_state(self) -> None:
        oms = OMS()
        self.assertEqual(len(oms.orders), 0)
        self.assertEqual(oms.demo.cash, Decimal("1000"))
        self.assertFalse(oms.live.enabled)


class ExchangeBridgeTests(unittest.TestCase):
    def test_default_is_disabled_and_unverified(self) -> None:
        bridge = ExchangeBridge(ExchangeConfig(exchange_id="okx"))
        info = bridge.describe()
        self.assertFalse(info["enabled"])
        self.assertFalse(info["verified"])
        self.assertEqual(info["status"], ExchangeStatus.UNVERIFIED.value)
        with self.assertRaises(PermissionError):
            bridge.place_order("BTC/USDT", "BUY", 1.0, live_authorized=True)
        with self.assertRaises(PermissionError):
            bridge.cancel_all(live_authorized=True)

    def test_credentials_are_read_only_from_env_names_and_never_in_repr(self) -> None:
        secret = "do-not-leak-this-value"
        config = ExchangeConfig(
            exchange_id="okx", api_key_env="TEST_NB_API_KEY",
            api_secret_env="TEST_NB_API_SECRET",
        )
        with patch.dict(os.environ, {"TEST_NB_API_KEY": "dummy", "TEST_NB_API_SECRET": secret}):
            bridge = ExchangeBridge(config)
            self.assertTrue(config.has_credentials())
            self.assertNotIn(secret, repr(bridge))
            self.assertNotIn(secret, str(bridge.describe()))
            self.assertEqual(config.credential_env_names()["api_secret_env"], "TEST_NB_API_SECRET")

    def test_no_ccxt_import_when_unverified(self) -> None:
        bridge = ExchangeBridge(ExchangeConfig(exchange_id="okx"))
        with self.assertRaises(PermissionError):
            bridge.fetch_ticker("BTC/USDT")


class StaticGuardTests(unittest.TestCase):
    def _read(self, relative: str) -> str:
        return (ROOT / relative).read_text(encoding="utf-8")

    def test_routes_contain_required_paths_and_rbac(self) -> None:
        routes = self._read("backend/app/api/routes.py")
        for token in (
            "/api/oms/kill-switch", "/api/oms/status", "/api/exchange/sources",
            "authorize_kill_switch", "get_oms", "PermissionDenied", "RBAC_DENIED",
        ):
            with self.subTest(token=token):
                self.assertIn(token, routes)

    def test_main_only_adds_include_router(self) -> None:
        main = self._read("backend/app/main.py")
        self.assertIn("app.include_router(api_router)", main)
        self.assertIn('@app.get("/health")', main)
        self.assertIn('@app.get("/api/status")', main)

    def test_sources_endpoint_uses_probe_manifest(self) -> None:
        routes = self._read("backend/app/api/routes.py")
        self.assertIn("from scripts.probe_sources import build_probe_manifest", routes)


@unittest.skipUnless(FASTAPI_AVAILABLE, "本机未安装 fastapi/httpx，端点测试跳过（不伪装通过）")
class EndpointIntegrationTests(unittest.TestCase):
    """仅在装有 FastAPI 的环境运行；云端当前会 skip。"""

    def setUp(self) -> None:
        from backend.app.api.routes import get_oms, router

        self.oms = OMS()
        self.app = FastAPI()
        self.app.include_router(router)
        self.app.dependency_overrides[get_oms] = lambda: self.oms
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()

    def test_kill_switch_operator_succeeds_with_real_counts(self) -> None:
        response = self.client.post("/api/oms/kill-switch", headers={"X-Role": "operator"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["cancelled"], {"demo": 0, "live": 0})
        self.assertTrue(body["live_locked"])
        self.assertFalse(self.oms.live.enabled)

    def test_kill_switch_viewer_denied(self) -> None:
        response = self.client.post("/api/oms/kill-switch", headers={"X-Role": "viewer"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["detail"]["error"], "RBAC_DENIED")

    def test_oms_status_returns_real_fields(self) -> None:
        response = self.client.get("/api/oms/status", headers={"X-Role": "viewer"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["orders_total"], 0)
        self.assertEqual(body["demo_cash"], "1000")
        self.assertTrue(body["live_locked"])

    def test_exchange_sources_default_unverified(self) -> None:
        response = self.client.get("/api/exchange/sources", headers={"X-Role": "viewer"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["network_access"], "NONE")
        self.assertTrue(body["sources"])
        for source in body["sources"]:
            with self.subTest(source=source["source_id"]):
                self.assertEqual(source["status"], "UNVERIFIED")
                self.assertFalse(source["enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
