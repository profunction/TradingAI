"""CCXT 交易所桥接骨架（Phase 6）。

硬约束：
- ccxt 延迟 import：未安装 / 未验证时不产生任何网络行为。
- 默认 enabled=False、verified=False、status=UNVERIFIED；禁止宣称已连接。
- 只保存环境变量名，不保存密钥值；日志与 repr 不含任何凭据。
- Live 下单 / 撤单必须先经用户显式授权且通过地区探针验证；未授权直接拒绝，
  绝不返回伪造成交结果。真实下单接口需目标电脑实测后接入。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from typing import Any


class ExchangeStatus(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    UNAVAILABLE = "UNAVAILABLE"
    DISABLED = "DISABLED"


@dataclass
class ExchangeConfig:
    """交易所配置：只保存环境变量名，不保存密钥值。"""

    exchange_id: str
    enabled: bool = False
    verified: bool = False
    api_key_env: str = ""
    api_secret_env: str = ""
    passphrase_env: str = ""
    sandbox: bool = True

    def credential_env_names(self) -> dict[str, str]:
        """返回环境变量名（不是值），供 GUI 显示配置状态。"""
        return {
            "api_key_env": self.api_key_env,
            "api_secret_env": self.api_secret_env,
            "passphrase_env": self.passphrase_env,
        }

    def has_credentials(self) -> bool:
        """只判断凭据是否存在，不读取或输出凭据内容。"""
        return all(
            name and bool(os.environ.get(name))
            for name in (self.api_key_env, self.api_secret_env)
            if name
        )


class ExchangeBridge:
    """单个交易所的只读行情 / 受控执行桥。"""

    def __init__(self, config: ExchangeConfig) -> None:
        self.config = config
        self.status = ExchangeStatus.UNVERIFIED
        self._client: Any = None

    def __repr__(self) -> str:  # 防止日志意外打印密钥
        return (
            f"ExchangeBridge(exchange_id={self.config.exchange_id!r}, "
            f"enabled={self.config.enabled}, verified={self.config.verified}, "
            f"status={self.status.value}, "
            f"credentials_from_env={bool(self.config.credential_env_names())})"
        )

    def describe(self) -> dict[str, Any]:
        """返回可用于状态页的安全描述；不含密钥值。"""
        return {
            "exchange_id": self.config.exchange_id,
            "enabled": self.config.enabled,
            "verified": self.config.verified,
            "status": self.status.value,
            "sandbox": self.config.sandbox,
            "credential_env_names": self.config.credential_env_names(),
            "credentials_present": self.config.has_credentials(),
            "note": "未实测前一律 UNVERIFIED；本桥不联网、不下单。",
        }

    @staticmethod
    def _load_ccxt() -> Any:
        """延迟加载 ccxt；缺失时明确报错，不静默降级为模拟数据。"""
        try:
            import ccxt  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "ccxt 未安装；请在目标电脑安装 exchange extra 后再执行真实探针"
            ) from exc
        return ccxt

    def _assert_readable(self) -> None:
        if not self.config.enabled or not self.config.verified:
            raise PermissionError(
                f"{self.config.exchange_id} 未启用或未通过地区探针验证，禁止读取/连接"
            )

    def connect(self) -> None:
        """只读连接：必须通过探针验证；仅建立客户端，不产生交易指令。"""
        self._assert_readable()
        ccxt = self._load_ccxt()
        exchange_class = getattr(ccxt, self.config.exchange_id, None)
        if exchange_class is None:
            raise ValueError(f"ccxt 不支持交易所 {self.config.exchange_id}")
        credentials: dict[str, str] = {}
        if self.config.api_key_env and os.environ.get(self.config.api_key_env):
            credentials["apiKey"] = os.environ[self.config.api_key_env]
        if self.config.api_secret_env and os.environ.get(self.config.api_secret_env):
            credentials["secret"] = os.environ[self.config.api_secret_env]
        if self.config.passphrase_env and os.environ.get(self.config.passphrase_env):
            credentials["password"] = os.environ[self.config.passphrase_env]
        self._client = exchange_class({
            **credentials,
            "enableRateLimit": True,
            "sandbox": self.config.sandbox,
        })

    def fetch_ticker(self, symbol: str) -> dict[str, Any]:
        """只读行情；无客户端时先 connect，不返回任何样例价格。"""
        if self._client is None:
            self.connect()
        return self._client.fetch_ticker(symbol)

    def place_order(self, symbol: str, side: str, amount: float, *, live_authorized: bool) -> None:
        """真实下单：未授权直接拒绝；已授权也尚未接入，禁止伪造成功。"""
        self._assert_readable()
        if not live_authorized:
            raise PermissionError("Live 下单必须用户显式授权；当前未授权")
        raise NotImplementedError(
            "真实下单接口须在目标电脑完成交易所 API 实测与 Kill Switch 验证后接入"
        )

    def cancel_all(self, *, live_authorized: bool) -> None:
        """批量撤单：未授权直接拒绝；已授权也尚未接入。"""
        self._assert_readable()
        if not live_authorized:
            raise PermissionError("撤单需要用户显式授权；当前未授权")
        raise NotImplementedError("真实撤单接口须在目标电脑实测后接入")


__all__ = ["ExchangeStatus", "ExchangeConfig", "ExchangeBridge"]
