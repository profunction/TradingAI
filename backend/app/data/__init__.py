"""Central Data Engine 占位包（M03，Phase 1）。

Phase 1：仅定义职责边界，禁止虚构行情数据。

实现约束（架构边界 B2/B4/B6）：
- Source Adapter → Normalize → Quality Gate → Cross Validator → Snapshot Manager
  → Query API → Data Gate；研究图只能经 Query API 读数据。
- 每条记录带 source/exchange/symbol/timestamp/received_time/data_age/quality_status/snapshot_id。
- 外部源默认 UNVERIFIED；GUI 禁止把「配置存在」显示为「连接成功」。
- STALE/MISSING/DIVERGENT/UNAVAILABLE 一律由 Data Gate 阻断新授权。
- 同一轮研究绑定不可变 snapshot_id；独立验证使用单独 query_id，不得覆盖共享快照。
"""
