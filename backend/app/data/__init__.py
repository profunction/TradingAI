"""Central Data Engine 公共 API（M03，Phase 1）。

本包是 Nightbrew 统一实时数据中心。研究图、策略与 Demo/Live 只能经本包的
Query API 读数据；Data Gate 是 Decision Engine 之前的独立确定性检查，
输出 ALLOW/WAIT/BLOCK/CANCEL，AI 不可覆盖。

实现约束（架构边界 B2/B4/B6）：
- Source Adapter → Normalize → Quality Gate → Cross Validator → Snapshot Manager
  → Query API → Data Gate；研究图只能经 Query API 读数据。
- 每条记录带 source/exchange/symbol/timestamp/received_time/data_age/
  quality_status/snapshot_id 八个强制字段。
- 外部源默认 UNVERIFIED / UNSUPPORTED 且 enabled=false；GUI 禁止把「配置存在」
  显示为「连接成功」；未验证源调用 get_live_price 一律返回 UNAVAILABLE。
- STALE/MISSING/DIVERGENT/UNAVAILABLE 一律由 Data Gate 阻断新授权。
- 同一轮研究绑定不可变 snapshot_id；独立验证使用单独 query_id，
  不得覆盖共享快照。
- 函数目录不含任何下单 / 撤单 / 转账函数；AI 无写权限。

Cloud-First：全部模块纯标准库，不联网、不连真实 DB、不装依赖、不写密钥。
真实行情接线、地区探针与数据库迁移执行由目标 Windows 电脑完成。
"""

from __future__ import annotations

from backend.app.data.adapters import (
    AdapterConfig,
    AdapterRegistry,
    AdapterResult,
    ReconnectPolicy,
    ReconnectStateMachine,
    SourceAdapter,
)
from backend.app.data.engine import (
    FUNCTION_CATALOG,
    FUNCTION_NAMES,
    CentralDataEngine,
    FunctionSpec,
)
from backend.app.data.gate import (
    DataGate,
    GateDecision,
    GateInput,
    GateResult,
    describe_matrix,
)
from backend.app.data.quality import (
    AGE_THRESHOLDS,
    DB_QUALITY_STATUSES,
    TTL_BY_CHANNEL,
    CanonicalRecord,
    DedupIndex,
    QualityStatus,
    RollingMadDetector,
    canonical_json,
    cross_validate,
    dedup_key,
    sha256_hex,
    ttl_ms_for,
)
from backend.app.data.registry import (
    DataSourceRegistry,
    SourceEntry,
    SourceKind,
    SourceNotAvailableError,
    SourceStatus,
)
from backend.app.data.snapshot import (
    Snapshot,
    SnapshotManager,
    SnapshotMode,
    SnapshotStatus,
    parse_snapshot_id,
)

# 与第 19 节集成测试的公共名称对齐：QueryAPI / SourceRegistry 是真实实现类
# 的包级别名，避免出现「接口已实现但包未导出」的集成缺口。
QueryAPI = CentralDataEngine
SourceRegistry = DataSourceRegistry

__all__ = [
    "AGE_THRESHOLDS", "DB_QUALITY_STATUSES", "TTL_BY_CHANNEL",
    "CanonicalRecord", "DedupIndex", "QualityStatus", "RollingMadDetector",
    "canonical_json", "cross_validate", "dedup_key", "sha256_hex", "ttl_ms_for",
    "Snapshot", "SnapshotManager", "SnapshotMode", "SnapshotStatus",
    "parse_snapshot_id",
    "DataGate", "GateDecision", "GateInput", "GateResult", "describe_matrix",
    "DataSourceRegistry", "SourceEntry", "SourceKind",
    "SourceNotAvailableError", "SourceStatus",
    "AdapterConfig", "AdapterRegistry", "AdapterResult", "ReconnectPolicy",
    "ReconnectStateMachine", "SourceAdapter",
    "FUNCTION_CATALOG", "FUNCTION_NAMES", "CentralDataEngine", "FunctionSpec",
    "QueryAPI", "SourceRegistry",
]
