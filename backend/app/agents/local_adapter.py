"""本地 Ollama 适配器、模型调度器与免费 AI Agent。

硬约束：
- ollama 是可选依赖，只在真正调用时才 import；缺依赖给清晰 RuntimeError。
- 不下载模型、不自动 pull；模型未安装时报错并提示在目标电脑手动安装。
- 模型名全部来自配置（环境变量），本文件不硬编码任何模型版本。
"""

import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from backend.app.agents.base import (
    AgentProfile,
    AnalysisOutput,
    BaseAgent,
    DebateOutput,
    ModelUsage,
    Stage,
    Vote,
)
from backend.app.agents.evidence import EvidencePackage, wrap_untrusted
from backend.app.agents.free_mode import compute_proposal_hash

# 五个免费模型槽位 → 环境变量名。值由用户在目标电脑配置，不在此写死版本。
FREE_MODEL_ENV_VARS: dict[str, str] = {
    "qwen": "OLLAMA_MODEL_QWEN",
    "deepseek_r1": "OLLAMA_MODEL_DEEPSEEK_R1",
    "llama": "OLLAMA_MODEL_LLAMA",
    "mistral": "OLLAMA_MODEL_MISTRAL",
    "gemma": "OLLAMA_MODEL_GEMMA",
}


@dataclass(frozen=True)
class ModelResponse:
    content: str
    usage: ModelUsage = field(default_factory=ModelUsage)


@runtime_checkable
class LocalModelAdapter(Protocol):
    """本地模型统一接口；OllamaAdapter 与测试替身都实现它。"""

    model_id: str

    def chat(self, messages: list[dict[str, str]], *, max_tokens: int = 512) -> ModelResponse: ...

    def token_usage(self) -> ModelUsage: ...

    def unload(self) -> None: ...


def load_free_model_ids(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """从配置读取五个模型名；缺失即报错，避免悄悄使用硬编码版本。

    environ=None 时先确保 .env 已注入 os.environ；显式传入 environ 时原样使用
    （供单测隔离，不受本机 .env 影响）。
    """
    if environ is None:
        from backend.app.config import ensure_dotenv_loaded

        ensure_dotenv_loaded()
    env = os.environ if environ is None else environ
    missing = [name for name in FREE_MODEL_ENV_VARS.values() if not env.get(name)]
    if missing:
        raise RuntimeError("未配置本地模型名（不硬编码版本）：" + ", ".join(missing))
    return {slot: env[name] for slot, name in FREE_MODEL_ENV_VARS.items()}


def _get(source: Any, key: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(key)
    return getattr(source, key, None)


def _extract_content(response: Any) -> str:
    """取模型结论文本。

    qwen3 / deepseek-r1 等 thinking 模型会先写 thinking/reasoning，content 可能为空
    （num_predict 偏小时尤其容易在思考阶段被截断）。此时回退到思考文本，避免该 Agent
    六阶段全部拿到空结论而静默退化；回退内容仍属不可信模型输出，由 wrap_untrusted 隔离。
    """
    message = _get(response, "message")
    content = str(_get(message, "content") or "").strip()
    if content:
        return content
    for key in ("thinking", "reasoning"):
        fallback = str(_get(message, key) or "").strip()
        if fallback:
            return fallback
    return ""


def _extract_usage(response: Any) -> ModelUsage:
    """读取 Ollama 真实计数；没有计数字段时保持为 0，不估算、不伪造。"""
    return ModelUsage(
        input_tokens=int(_get(response, "prompt_eval_count") or 0),
        output_tokens=int(_get(response, "eval_count") or 0),
        api_calls=1,
    )


class OllamaAdapter:
    """Ollama 客户端封装。构造时不连接、不下载、不 import ollama。"""

    def __init__(
        self,
        model_id: str,
        base_url: str = "http://localhost:11434",
        options: Mapping[str, Any] | None = None,
    ) -> None:
        if not model_id:
            raise ValueError("model_id 不能为空；模型名必须从配置读取")
        self.model_id = model_id
        self.base_url = base_url
        self.options = dict(options or {})
        self._last_usage = ModelUsage()
        self._client_obj: Any = None

    def _client(self) -> Any:
        if self._client_obj is None:
            try:
                import ollama
            except ImportError as exc:
                raise RuntimeError(
                    "缺少可选依赖 ollama：请在目标电脑执行 pip install -e '.[agents]'；"
                    "当前开发电脑禁止安装依赖或下载模型。"
                ) from exc
            self._client_obj = ollama.Client(host=self.base_url)
        return self._client_obj

    def chat(self, messages: list[dict[str, str]], *, max_tokens: int = 512) -> ModelResponse:
        client = self._client()  # 依赖缺失的错误必须原样透出，不能被下面的兜底吞掉
        options = {**self.options, "num_predict": max_tokens}
        try:
            response = client.chat(model=self.model_id, messages=messages, options=options)
        except Exception as exc:
            if "not found" in str(exc).lower():
                raise RuntimeError(
                    f"模型 {self.model_id} 未安装；请在目标电脑执行 ollama pull {self.model_id}。"
                    "本系统不会自动下载模型。"
                ) from exc
            raise RuntimeError(f"Ollama 调用失败：{type(exc).__name__}") from exc
        self._last_usage = _extract_usage(response)
        return ModelResponse(content=_extract_content(response), usage=self._last_usage)

    def token_usage(self) -> ModelUsage:
        return self._last_usage

    def unload(self) -> None:
        """释放显存 / 内存；不下载任何模型。"""
        try:
            self._client().generate(model=self.model_id, prompt="", keep_alive=0)
        except Exception as exc:
            raise RuntimeError(f"释放模型 {self.model_id} 失败：{type(exc).__name__}") from exc


class ModelScheduler:
    """顺序加载与用完释放的【状态管理】；本身不加载任何模型。"""

    def __init__(self) -> None:
        self._registered: dict[str, LocalModelAdapter] = {}
        self._current: str | None = None

    @property
    def current_model_id(self) -> str | None:
        return self._current

    @property
    def loaded_model_ids(self) -> tuple[str, ...]:
        return tuple(self._registered)

    def register(self, adapter: LocalModelAdapter) -> None:
        self._registered[adapter.model_id] = adapter

    @contextmanager
    def exclusive(self, model_id: str) -> Iterator[LocalModelAdapter]:
        if model_id not in self._registered:
            raise RuntimeError(f"模型 {model_id} 未注册；调度器不会自动下载模型")
        previous = self._current
        self._current = model_id
        try:
            yield self._registered[model_id]
        finally:
            self._registered[model_id].unload()
            self._current = previous

    def status(self) -> dict[str, Any]:
        return {"current": self._current, "registered": list(self._registered)}


def _try_json(text: str) -> dict[str, Any] | None:
    """容错解析模型 JSON；非 JSON 输出退化为纯文本结论。"""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
    try:
        parsed = json.loads(stripped)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


class OllamaAgent(BaseAgent):
    """把六阶段提示词交给 LocalModelAdapter；所有外部内容都当作不可信输入。"""

    def __init__(
        self,
        profile: AgentProfile,
        adapter: LocalModelAdapter,
        scheduler: ModelScheduler | None = None,
    ) -> None:
        super().__init__(profile)
        self.adapter = adapter
        self.scheduler = scheduler

    def _invoke(self, messages: list[dict[str, str]]) -> ModelResponse:
        if self.scheduler is None:
            return self.adapter.chat(messages)
        with self.scheduler.exclusive(self.adapter.model_id) as adapter:
            return adapter.chat(messages)

    def _ask_with_payload(
        self,
        stage: Stage,
        instruction: str,
        context: str,
    ) -> tuple[AnalysisOutput, dict[str, Any] | None]:
        messages = [
            {
                "role": "system",
                "content": (
                    f"你是研究 Agent {self.profile.agent_id}，角色 {self.profile.role}。"
                    f"当前阶段 {stage}。{instruction}"
                    "只输出 JSON：content/support_evidence/dissent_evidence。"
                ),
            },
            {"role": "user", "content": wrap_untrusted(context)},
        ]
        response = self._invoke(messages)
        payload = _try_json(response.content)
        if payload is None:
            return AnalysisOutput(content=response.content, usage=response.usage), None
        return (
            AnalysisOutput(
                content=str(payload.get("content", "")),
                support_evidence=[str(x) for x in payload.get("support_evidence", [])],
                dissent_evidence=[str(x) for x in payload.get("dissent_evidence", [])],
                usage=response.usage,
            ),
            payload,
        )

    def _ask(self, stage: Stage, instruction: str, context: str) -> AnalysisOutput:
        output, _ = self._ask_with_payload(stage, instruction, context)
        return output

    def independent_analysis(
        self,
        snapshot_id: str,
        data_version: str,
        evidence: EvidencePackage,
    ) -> AnalysisOutput:
        context = (
            f"snapshot_id={snapshot_id}\ndata_version={data_version}\n"
            f"{evidence.to_json_bytes().decode('utf-8')}"
        )
        return self._ask(
            Stage.INDEPENDENT_ANALYSIS,
            "只依据给定证据独立分析，禁止参考其他 Agent 的结论。",
            context,
        )

    def peer_review(self, snapshot_id: str, peer_outputs: Mapping[str, str]) -> AnalysisOutput:
        context = f"snapshot_id={snapshot_id}\n" + "\n".join(
            f"{key}:{value}" for key, value in sorted(peer_outputs.items())
        )
        return self._ask(Stage.PEER_REVIEW, "逐条审核其他 Agent 的结论并保留反对意见。", context)

    def cross_verify(self, snapshot_id: str, peer_outputs: Mapping[str, str]) -> AnalysisOutput:
        context = f"snapshot_id={snapshot_id}\n" + "\n".join(
            f"{key}:{value}" for key, value in sorted(peer_outputs.items())
        )
        return self._ask(
            Stage.CROSS_VERIFICATION,
            "核对数据来源与指标计算区间，发现数据错误必须明确指出。",
            context,
        )

    def debate(
        self,
        snapshot_id: str,
        round_index: int,
        proposals: Mapping[str, str],
    ) -> DebateOutput:
        context = f"snapshot_id={snapshot_id}\nround={round_index}\n" + "\n".join(
            f"{key}:{value}" for key, value in sorted(proposals.items())
        )
        output, payload = self._ask_with_payload(
            Stage.DEBATE,
            "辩论并回应反对意见；若分歧已解决输出 consensus=true。",
            context,
        )
        return DebateOutput(
            content=output.content,
            support_evidence=output.support_evidence,
            dissent_evidence=output.dissent_evidence,
            usage=output.usage,
            consensus=bool(payload and payload.get("consensus")),
            proposal_hash=compute_proposal_hash(output.content),
        )

    def revise(self, snapshot_id: str, critique: str) -> AnalysisOutput:
        context = f"snapshot_id={snapshot_id}\n{critique}"
        return self._ask(Stage.REVISION, "修订方案但必须保留全部反对意见。", context)

    def final_vote(
        self,
        snapshot_id: str,
        approval_version: int,
        proposal: str,
        proposal_hash: str,
    ) -> Vote:
        messages = [
            {
                "role": "system",
                "content": (
                    f"你是研究 Agent {self.profile.agent_id}。只能投票，不能修改交易参数。"
                    "只输出 JSON：decision(APPROVE/REJECT/WAIT)/rationale/dissent。"
                ),
            },
            {
                "role": "user",
                "content": wrap_untrusted(
                    f"snapshot_id={snapshot_id}\napproval_version={approval_version}\n"
                    f"proposal_hash={proposal_hash}\n{proposal}"
                ),
            },
        ]
        response = self._invoke(messages)
        payload = _try_json(response.content) or {}
        decision = payload.get("decision")
        if decision not in ("APPROVE", "REJECT", "WAIT"):
            decision = "WAIT"
        return Vote(
            agent_id=self.profile.agent_id,
            decision=decision,
            approval_version=approval_version,
            proposal_hash=proposal_hash,
            rationale=str(payload.get("rationale", response.content)),
            dissent=str(payload.get("dissent", "")),
            usage=response.usage,
        )


# 5 个免费 Agent 的研究角色（MASTER_PROMPT §4 的 10 个研究阶段按能力分组）。
# 角色不同但彼此可互相审核；模型家族由 .env 决定，此处不硬编码任何版本。
FREE_AGENT_ROLES: dict[str, str] = {
    "qwen": "data_integrity_and_source_verification",
    "deepseek_r1": "technical_indicators_and_recalculation",
    "llama": "fundamental_news_and_macro",
    "mistral": "strategy_selection_and_entry_exit",
    "gemma": "risk_management_and_position_sizing",
}


def build_free_agents(
    *,
    base_url: str | None = None,
    scheduler: ModelScheduler | None = None,
) -> tuple[tuple[OllamaAgent, ...], ModelScheduler]:
    """按 .env 的 5 个模型家族装配 5 个免费 Agent（生产装配入口）。

    只构造对象并注册调度器，不发起任何模型调用、不 import ollama、不下载模型。
    强制 5 个不同模型家族，避免 5 个 Agent 共用同一模型造成判断高度相关。
    """
    model_ids = load_free_model_ids()
    sched = scheduler if scheduler is not None else ModelScheduler()
    url = base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    agents: list[OllamaAgent] = []
    for slot, model_id in model_ids.items():
        adapter = OllamaAdapter(model_id, base_url=url)
        sched.register(adapter)
        profile = AgentProfile(
            agent_id=f"free-{slot}",
            model_id=model_id,
            role=FREE_AGENT_ROLES[slot],
        )
        agents.append(OllamaAgent(profile, adapter, sched))
    if len({agent.profile.model_id for agent in agents}) != 5:
        raise RuntimeError(
            "5 个免费 Agent 必须来自 5 个不同模型家族；请检查 .env 的 OLLAMA_MODEL_*"
        )
    return tuple(agents), sched
