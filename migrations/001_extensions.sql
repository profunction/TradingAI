-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 001
-- 文件：001_extensions.sql
-- 职责：扩展、公共 trigger 函数（DATABASE_SCHEMA.md §3.0）
-- 依赖：无（必须第一个执行）
-- 状态：本文件只是可执行 SQL 规格，尚未在任何环境执行；不代表数据源已连通。
-- 编码：UTF-8
-- =============================================================================

-- TimescaleDB 为双许可：tsl/ 外 Apache-2.0，tsl/ 内 Timescale License。
-- 自用一般不触发对外提供服务的限制，但须 legal-advisor 复核。
-- [PG-FALLBACK] 若法务判定 Timescale License 不可用：
--   1) 跳过下面 CREATE EXTENSION timescaledb 这一行（保留 pgcrypto）；
--   2) 002_core_market.sql 中用 [PG-FALLBACK] 注释块里的原生 RANGE 分区替代
--      create_hypertable / compression / retention 语句；
--   3) 008_views.sql 中用 [PG-FALLBACK] 注释块里的普通物化表替代连续聚合。
--   业务表 DDL、快照不可变、幂等、资金隔离约束与 METRICS.md 口径完全不变。
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
-- 可选：CREATE EXTENSION IF NOT EXISTS pg_cron;  -- 归档 / 保留定时任务（目标电脑配置）

-- 通用 updated_at 维护函数：orders / data_source_registry 等表复用。
CREATE OR REPLACE FUNCTION fn_set_updated_at() RETURNS trigger AS $$
BEGIN
  NEW.updated_at := now();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 快照不可变触发器（DATABASE_SCHEMA.md §3.0 / DATA_CENTER.md §4.4）：
-- data_snapshots 只允许 INSERT 与状态字段更新；payload 与 payload_digest 禁止 UPDATE。
-- 验收 S02：向 data_snapshots.payload 发 UPDATE 应抛出
--   'snapshot payload/digest is immutable'。
CREATE OR REPLACE FUNCTION fn_snapshot_immutable() RETURNS trigger AS $$
BEGIN
  IF NEW.payload IS DISTINCT FROM OLD.payload
     OR NEW.payload_digest IS DISTINCT FROM OLD.payload_digest THEN
    RAISE EXCEPTION 'snapshot payload/digest is immutable';
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
