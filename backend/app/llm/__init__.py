"""LLM 网关占位包（M06，Phase 3）。

Phase 1：仅定义职责边界，不发起任何 AI 调用。

实现约束（来自 docs/OPEN_SOURCE_RESEARCH.md）：
- LiteLLM 主目录为 MIT，只使用主目录；不要触碰 litellm/enterprise/（单独许可）。
- Langfuse 主目录为 MIT Expat，只使用主目录；不要触碰 ee/、web/src/ee/（单独许可）。
- 模型版本由配置/DB 驱动，不硬编码；模型提供方由 MODEL_PROVIDER 切换 Ollama / LiteLLM。
- Evidence Package 只发送压缩后的结构化证据，禁止默认发送完整历史 K 线与全部讨论。
- Function Calling 白名单只包含只读数据查询与 vote 提交；AI 工具中永远不含下单接口。
  下单权只在 backend/app/execution/（OMS）。
"""
