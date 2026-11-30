"""外部量化策略的进程隔离信号桥（骨架）。

硬约束（docs/OPEN_SOURCE_RESEARCH.md）：
- OctoBot / Freqtrade / FreqAI / NostalgiaForInfinity 为 GPL-3.0，禁止复制源码进核心库，
  本模块只定义进程间信号契约，不 import 其 Python 包，也不 pip 安装。
- 所有桥接进程默认 enabled=False、不下单；只有 OMS 能执行订单。
- NFI 默认参数含 unlimited stake，与 0.5% 单笔风控冲突，仅作回测对照，禁止 Live。
- 信号文件由外部进程按契约写入；没有文件 / 格式错误时返回 HOLD，禁止伪造收益。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from backend.app.strategies.adapter import (
    CostModel,
    MarketState,
    Signal,
    SignalDirection,
    StrategyAdapter,
)


def _parse_iso(value: str) -> datetime:
    """解析外部进程写入的 UTC 时间戳；拒绝无时区的值。"""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("时间戳必须带时区")
    return parsed.astimezone(timezone.utc)


def _decimal(value: Any) -> Decimal:
    """安全转换为 Decimal，拒绝 NaN/Infinity。"""
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("非有限数值")
    return result


@dataclass
class BridgeConfig:
    """进程桥配置；默认全部关闭，避免任何意外的外部调用。"""

    enabled: bool = False
    command: tuple[str, ...] = ()
    cwd: str | None = None
    signal_file: str | None = None
    symbol: str = ""
    exchange: str = ""
    fee_bps: Decimal = Decimal("10")
    slippage_bps: Decimal = Decimal("5")
    extra_args: tuple[str, ...] = field(default_factory=tuple)


class ProcessBridge(StrategyAdapter):
    """进程隔离桥：只读取外部进程产出的信号 JSON，不调用其下单接口。

    外部信号 JSON 契约（字段缺失即视为无信号）：
      snapshot_id, symbol, direction(BUY/SELL/HOLD), entry_low, entry_high,
      stop_loss, take_profit, gross_return_bps, data_timestamp, expires_at
    """

    def __init__(
        self,
        strategy_id: str,
        config: BridgeConfig | None = None,
        live_allowed: bool = True,
    ) -> None:
        super().__init__(strategy_id=strategy_id, live_allowed=live_allowed)
        self.config = config or BridgeConfig()
        self._process: Any = None
        self.cost_model = CostModel(
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
        )

    # ---------- 进程生命周期：默认不启动 ----------
    def start(self) -> None:
        """启动外部进程；必须显式 enabled=True 且提供命令，否则拒绝。"""
        import subprocess  # 延迟 import：无外部进程时零依赖

        if not self.config.enabled:
            raise RuntimeError(f"策略 {self.strategy_id} 未启用，禁止启动外部进程")
        if not self.config.command:
            raise RuntimeError(f"策略 {self.strategy_id} 未配置命令")
        if self._process is not None and self._process.poll() is None:
            return
        self._process = subprocess.Popen(
            list(self.config.command) + list(self.config.extra_args),
            cwd=self.config.cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def stop(self) -> None:
        """仅终止本桥启动的进程；不触碰其他交易机器人。"""
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            self._process.wait(timeout=10)
        self._process = None

    # ---------- 信号契约 ----------
    def generate_signal(self, snapshot_id: str) -> Signal:
        """从信号文件读取结果；无文件/无匹配快照时返回 HOLD。"""
        path = self.config.signal_file
        if not self.config.enabled or not path:
            return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                               self.strategy_id, "BRIDGE_DISABLED")
        signal_file = Path(path)
        if not signal_file.is_file():
            return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                               self.strategy_id, "SIGNAL_FILE_MISSING")
        try:
            payload = json.loads(signal_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                               self.strategy_id, "SIGNAL_FILE_INVALID")

        if payload.get("snapshot_id") != snapshot_id:
            return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                               self.strategy_id, "SNAPSHOT_MISMATCH")
        try:
            direction = SignalDirection(str(payload["direction"]).upper())
            if direction is SignalDirection.HOLD:
                return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                                   self.strategy_id, "EXTERNAL_HOLD")
            entry_low = _decimal(payload["entry_low"])
            entry_high = _decimal(payload["entry_high"])
            stop_loss = _decimal(payload["stop_loss"])
            take_profit = _decimal(payload["take_profit"])
            gross_bps = _decimal(payload["gross_return_bps"])
            data_ts = _parse_iso(str(payload["data_timestamp"]))
            expires_at = _parse_iso(str(payload["expires_at"]))
        except (KeyError, TypeError, ValueError, InvalidOperation):
            return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                               self.strategy_id, "SIGNAL_PAYLOAD_INVALID")

        if entry_low <= 0 or entry_high < entry_low or stop_loss <= 0 or take_profit <= 0:
            return Signal.hold(snapshot_id, self.config.symbol, self.config.exchange,
                               self.strategy_id, "SIGNAL_VALUES_INVALID")

        net_return = self.cost_model.net_return(gross_bps)
        return Signal(
            snapshot_id=snapshot_id,
            symbol=str(payload.get("symbol") or self.config.symbol),
            exchange=str(payload.get("exchange") or self.config.exchange),
            direction=direction,
            entry_zone=(entry_low, entry_high),
            stop_loss=stop_loss,
            take_profit=take_profit,
            expected_net_return=net_return,  # 已扣手续费与滑点
            data_timestamp=data_ts,
            expires_at=expires_at,
            strategy_id=self.strategy_id,
            market_state=MarketState.NO_TRADE,  # 由中枢 MarketState 分类覆盖，不信任外部自报
        )

    def expected_net_return(self, sig: Signal) -> Decimal:
        """不重算外部信号已声明的净收益；由 CostModel 统一口径校验。"""
        if sig.direction is SignalDirection.HOLD:
            return Decimal("0")
        return sig.expected_net_return


# ---------------------------------------------------------------------------
# 具体桥：全部继承 ProcessBridge，初始化即 disable_order_execution()
# ---------------------------------------------------------------------------
class HummingbotArbitrageBridge(ProcessBridge):
    """Hummingbot 套利策略桥（Apache-2.0）。仅取信号，禁用其下单通道。"""

    def __init__(self, config: BridgeConfig | None = None) -> None:
        super().__init__("hummingbot.arbitrage", config)


class HummingbotMarketMakingBridge(ProcessBridge):
    """Hummingbot 做市策略桥。双边挂单有库存风险，必须经 Risk Engine 单独审核。"""

    def __init__(self, config: BridgeConfig | None = None) -> None:
        super().__init__("hummingbot.market_making", config)


class OctoBotGridBridge(ProcessBridge):
    """OctoBot 网格策略桥（GPL-3.0）：仅进程隔离，不复制源码。"""

    def __init__(self, config: BridgeConfig | None = None) -> None:
        super().__init__("octobot.grid", config)


class OctoBotDcaBridge(ProcessBridge):
    """OctoBot DCA 策略桥：有限风险 DCA，禁止 Martingale 式无限补仓。"""

    def __init__(self, config: BridgeConfig | None = None) -> None:
        super().__init__("octobot.dca", config)


class FreqtradeBridge(ProcessBridge):
    """Freqtrade 策略桥（GPL-3.0）：只接回测/dry-run 信号，禁用实盘执行。"""

    def __init__(self, config: BridgeConfig | None = None) -> None:
        super().__init__("freqtrade.strategy", config)


class FreqAIBridge(ProcessBridge):
    """FreqAI 桥：训练在独立进程；禁止 live 自动再训练改写实盘策略/风险规则。"""

    def __init__(self, config: BridgeConfig | None = None, live_auto_retrain: bool = False) -> None:
        if live_auto_retrain:
            raise ValueError(
                "FreqAI 的 live 自动再训练与 MASTER_PROMPT §16 冲突，禁止开启；"
                "模型更新必须先回测、Demo 验证并经用户批准"
            )
        super().__init__("freqai.predictor", config)
        self.live_auto_retrain = False


class NFIBridge(ProcessBridge):
    """NostalgiaForInfinity 桥（GPL-3.0）。

    风险声明：默认参数含 unlimited stake，且要求固定 5m timeframe、6-12 个开仓，
    与本项目「单笔风险 0.5%、禁止无限补仓」直接冲突。
    仅允许作为回测对照组，live_allowed=False 由 Adapter 层强制拦截。
    """

    LIVE_CONFLICT_REASON = "NFI 默认 unlimited stake 与单笔 0.5% 风控冲突；仅作回测对照"

    def __init__(self, config: BridgeConfig | None = None) -> None:
        super().__init__("nostalgiaforInfinity.backtest_only", config, live_allowed=False)

    def assert_live_allowed(self) -> None:
        raise PermissionError(self.LIVE_CONFLICT_REASON)
