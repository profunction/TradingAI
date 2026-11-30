"""付费 AI 适配器（Phase 3）：LiteLLM 统一接入，延迟导入，无密钥落盘。

安全与合规：
- 只在真正发起调用时才 import litellm；云端静态检查与单测无需安装该可选依赖。
- 不 import litellm.enterprise（单独许可）；不使用任何企业版能力。
- API Key 每次调用时从环境变量读取，不存入对象属性、不写日志、不进入 repr。
- 付费调用前必须通过 BudgetController.reserve_call 预留；失败即拒绝调用。
- 模型版本从配置/环境变量读取，可修改；本文件只包含默认模型标识，不含任何价格。
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from backend.app.budget.controller import BudgetController
from backend.app.budget.rate_cards import (
    RateCardRepository,
    TokenUsage,
    calculate_cost,
    estimate_cost,
)


class ModelNotConfigured(RuntimeError):
    """API Key 或模型标识缺失：能力不可用，不发起任何请求。"""


class BudgetBlocked(RuntimeError):
    """预算预留失败：禁止调用付费 API。"""


@dataclass(frozen=True)
class Completion:
    """统一的模型返回结构，包含完整 token 拆分与延迟。"""

    text: str
    usage: TokenUsage
    model_id: str
    provider: str
    latency_ms: int
    finish_reason: str = "stop"


class CloudModelAdapter(Protocol):
    """付费层统一协议；免费层（Phase 2）不实现此协议。"""

    model_id: str

    def complete(
        self,
        prompt: str,
        *,
        session_id: str,
        agent_id: str,
        mode: str,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        cached_tokens_hint: int = 0,
    ) -> Completion: ...


@dataclass(frozen=True)
class PaidModelSlot:
    """一个可配置的付费模型槽位。key_env/model_env 均为环境变量名，不含密钥值。"""

    slot: str
    provider: str
    key_env: str
    model_env: str
    default_model_id: str


# 默认标识仅用于未配置环境变量时的占位；不是价格，且可随时通过环境变量覆盖。
PAID_MODEL_SLOTS: tuple[PaidModelSlot, ...] = (
    PaidModelSlot(
        "openai_gpt", "openai", "OPENAI_API_KEY", "MODEL_OPENAI_GPT", "openai/gpt-4o-mini"
    ),
    PaidModelSlot(
        "anthropic_claude", "anthropic", "ANTHROPIC_API_KEY",
        "MODEL_ANTHROPIC_CLAUDE", "anthropic/claude-3-5-haiku-latest",
    ),
    PaidModelSlot(
        "google_gemini", "google", "GOOGLE_API_KEY",
        "MODEL_GOOGLE_GEMINI", "gemini/gemini-1.5-flash",
    ),
    PaidModelSlot(
        "deepseek_api", "deepseek", "DEEPSEEK_API_KEY",
        "MODEL_DEEPSEEK", "deepseek/deepseek-chat",
    ),
    PaidModelSlot("qwen_api", "qwen", "QWEN_API_KEY", "MODEL_QWEN", "openai/qwen-plus"),
)


def resolve_model_id(slot: PaidModelSlot) -> str:
    """模型版本从环境变量读取；未设置时使用可覆盖的默认标识。"""
    return os.environ.get(slot.model_env, slot.default_model_id)


def _load_litellm():  # type: ignore[no-untyped-def]
    """延迟导入 LiteLLM 主包。

    本系统从不 import litellm.enterprise，也不使用任何企业版能力（单独许可）。
    这里只导入顶层包，避免云端静态检查阶段强依赖可选依赖。
    """
    try:
        import litellm  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - 云端未装依赖时的正常路径
        raise ModelNotConfigured(
            "未安装可选依赖 litellm；请在目标电脑安装 agents extra 后再启用付费模式"
        ) from exc
    return litellm


def _field(value: Any, name: str, default: Any = None) -> Any:
    """兼容 LiteLLM 的 dict 与对象两种返回形态。"""
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _parse_usage(response: Any, fallback_output_tokens: int) -> TokenUsage:
    raw = _field(response, "usage", {}) or {}
    details_in = _field(raw, "prompt_tokens_details", {}) or {}
    details_out = _field(raw, "completion_tokens_details", {}) or {}
    return TokenUsage(
        input_tokens=int(_field(raw, "prompt_tokens", 0) or 0),
        output_tokens=int(
            _field(raw, "completion_tokens", fallback_output_tokens) or fallback_output_tokens
        ),
        cached_tokens=int(
            _field(details_in, "cached_tokens", 0)
            or _field(raw, "cached_tokens", 0)
            or 0
        ),
        reasoning_tokens=int(
            _field(details_out, "reasoning_tokens", 0)
            or _field(raw, "reasoning_tokens", 0)
            or 0
        ),
        api_calls=1,
    )


class LiteLLMAdapter:
    """一个付费模型实例的适配器；所有调用都经过预算预留。"""

    def __init__(
        self,
        slot: PaidModelSlot,
        budget: BudgetController,
        rate_repository: RateCardRepository,
    ) -> None:
        self._slot = slot
        self._budget = budget
        self._rates = rate_repository
        self.model_id = resolve_model_id(slot)

    @property
    def slot(self) -> str:
        return self._slot.slot

    @property
    def provider(self) -> str:
        return self._slot.provider

    def __repr__(self) -> str:
        # 只暴露环境变量名，绝不暴露密钥值。
        return f"<LiteLLMAdapter slot={self._slot.slot} model={self.model_id}>"

    def is_configured(self) -> bool:
        """仅在环境变量存在密钥时视为可用；不打印也不缓存密钥。"""
        return bool(os.environ.get(self._slot.key_env))

    def complete(
        self,
        prompt: str,
        *,
        session_id: str,
        agent_id: str,
        mode: str,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        cached_tokens_hint: int = 0,
    ) -> Completion:
        api_key = os.environ.get(self._slot.key_env)
        if not api_key:
            raise ModelNotConfigured(f"缺少环境变量 {self._slot.key_env}，禁止调用")
        if mode != "HYBRID":
            raise ModelNotConfigured("付费模型只能在 HYBRID 模式调用")

        now = datetime.now().astimezone()
        card = self._rates.get_effective(self.provider, self.model_id, now)
        hint = TokenUsage(
            input_tokens=max(1, len(prompt) // 4),
            output_tokens=max_tokens,
            cached_tokens=max(0, cached_tokens_hint),
            reasoning_tokens=0,
            api_calls=1,
        )
        reservation = self._budget.reserve_call(
            estimate_cost(hint, card), session_id, agent_id, mode, now
        )
        if not reservation.allowed or reservation.reservation_id is None:
            raise BudgetBlocked(reservation.reason)

        started = time.monotonic()
        try:
            litellm = _load_litellm()
            response = litellm.completion(
                model=self.model_id,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=max_tokens,
                temperature=temperature,
                timeout=120,
                api_key=api_key,
            )
            usage = _parse_usage(response, max_tokens)
            text = str(_field(response, "content", "") or "")
            if not text:
                choices = _field(response, "choices", []) or []
                if choices:
                    message = _field(choices[0], "message", {}) or {}
                    text = str(_field(message, "content", "") or "")
            finish_reason = "stop"
            choices = _field(response, "choices", []) or []
            if choices:
                finish_reason = str(_field(choices[0], "finish_reason", "stop") or "stop")
        except Exception:
            self._budget.release(reservation.reservation_id, now)
            raise

        latency_ms = int((time.monotonic() - started) * 1000)
        actual = calculate_cost(usage, card)
        self._budget.commit(reservation.reservation_id, actual.total)
        return Completion(
            text=text,
            usage=usage,
            model_id=self.model_id,
            provider=self.provider,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )


def build_paid_adapters(
    budget: BudgetController,
    rate_repository: RateCardRepository,
    slots: Sequence[PaidModelSlot] = PAID_MODEL_SLOTS,
) -> list[LiteLLMAdapter]:
    """构造 5 个付费模型槽位；未配置密钥的槽位不启用，不模拟连通。"""
    adapters: list[LiteLLMAdapter] = []
    for slot in slots:
        adapter = LiteLLMAdapter(slot, budget, rate_repository)
        if adapter.is_configured():
            adapters.append(adapter)
    return adapters
