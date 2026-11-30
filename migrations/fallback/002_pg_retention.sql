-- =============================================================================
-- Nightbrew AI Trading Terminal — TimescaleDB 降级路径 002
-- 文件：migrations/fallback/002_pg_retention.sql
-- 职责：用「普通表 + 定期归档 + DROP 分区 / 分批 DELETE」替代 TimescaleDB 的
--       compression policy 与 retention policy；提供保留周期参数表与归档门禁。
-- 依赖：fallback/001_pg_partition.sql（分区表与 fn_ensure_all_partitions）、
--       主路径 004/005/006/007（普通业务表，尤其 orders / account_balances）
-- 互斥：本文件只属于降级路径，主路径不执行；主路径 008 亦不执行。
-- 状态：仅为可执行 SQL 规格，尚未在任何 PostgreSQL 实例执行。
-- 编码：UTF-8
-- =============================================================================

SET TIME ZONE 'UTC';

-- -----------------------------------------------------------------------------
-- 【压缩替代：功能降级，无等价能力】
-- 原生 PostgreSQL 没有 TimescaleDB 的列式压缩（compress_segmentby/orderby），
-- 本路径无法等价替代。降级后的实际影响与处置：
-- 1) 热表保持行存，磁盘占用与长区间顺序扫描成本明显高于压缩 chunk；
-- 2) 真正的容量收敛靠「先导出 Parquet 冷存 → 登记 DONE → 再 DROP 过期月分区」，
--    即下面的归档门禁 + fn_drop_expired_partitions()；DROP TABLE 分区是元数据级
--    删除，效率与 TimescaleDB 的 drop_chunks 接近；
-- 3) 可选重整（需停机或额外工具，本目录**不自动执行**，Cloud-First 下未验证）：
--      CLUSTER market_ticks_2026_11 USING ix_ticks_sym_time;
--      VACUUM (ANALYZE) market_ticks_2026_11;
--    pg_repack 可在线重整但需额外安装，按约束不在本机验证。
-- -----------------------------------------------------------------------------

-- -----------------------------------------------------------------------------
-- 保留周期参数（集中配置，禁止散落在脚本里硬编码）
-- strategy:
--   DROP_PARTITION —— 时序大表，整月分区元数据级删除（替代 drop_chunks）
--   DELETE_ROWS    —— 普通表，按时间列分批 DELETE（避免长事务与 WAL 峰值）
-- archive_before_delete=true 时，删除前必须存在覆盖该区间的 DONE 归档记录。
-- 未登记归档则跳过并告警，绝不误删（宁可漏删，不可丢数据）。
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS retention_policies (
  table_name            text PRIMARY KEY,
  strategy              text NOT NULL
    CHECK (strategy IN ('DROP_PARTITION','DELETE_ROWS')),
  time_column           text NOT NULL,
  retention_days        integer NOT NULL CHECK (retention_days > 0),
  archive_before_delete boolean NOT NULL DEFAULT true,
  batch_size            integer NOT NULL DEFAULT 10000 CHECK (batch_size > 0),
  enabled               boolean NOT NULL DEFAULT true,
  note                  text NOT NULL DEFAULT '',
  updated_at            timestamptz NOT NULL DEFAULT now()
);

INSERT INTO retention_policies
  (table_name, strategy, time_column, retention_days, batch_size, enabled, note) VALUES
 ('market_ticks','DROP_PARTITION','time',365,10000,true,
  '对应主路径 add_retention_policy(market_ticks, 365 days)'),
 ('candles','DROP_PARTITION','time',90,10000,true,
  '对应主路径 add_retention_policy(candles, 90 days)'),
 ('orderbook_snapshots','DROP_PARTITION','time',30,10000,true,
  '对应主路径 add_retention_policy(orderbook_snapshots, 30 days)'),
 ('fx_rates','DROP_PARTITION','time',730,10000,true,
  '对应主路径 add_retention_policy(fx_rates, 730 days)'),
 ('news_articles','DELETE_ROWS','fetched_at',90,5000,true,
  '外部文本保留 90 天后归档删除'),
 ('data_quality_events','DELETE_ROWS','detected_at',180,10000,true,
  '质量事件保留 180 天，供审计回溯'),
 ('api_usage','DELETE_ROWS','called_at',730,10000,true,
  '成本明细保留 2 年，与预算对账口径一致'),
 ('macro_indicators','DELETE_ROWS','released_at',3650,10000,false,
  '宏观修订值属历史事实，默认永久保留，不自动删除'),
 ('audit_logs','DELETE_ROWS','created_at',3650,10000,false,
  '主路径 007 已 REVOKE UPDATE/DELETE；追加写日志禁止自动删除，仅离线归档')
ON CONFLICT (table_name) DO NOTHING;

-- -----------------------------------------------------------------------------
-- Parquet 冷存归档登记（先归档，后删除的门禁依据）
-- 真实 Parquet 导出由目标电脑归档脚本实现（Python / pg → Parquet），
-- 本目录只提供登记表与门禁，不联网、不装依赖、不伪造归档完成。
-- object_key 由归档脚本写入（本地路径或对象存储键），
-- status 必须在导出成功后才置为 'DONE'。
-- period_from / period_to 一律 UTC，且按月首 00:00:00+00 对齐。
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS parquet_archive_log (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  table_name     text NOT NULL,
  period_from    timestamptz NOT NULL,
  period_to      timestamptz NOT NULL,
  row_count      bigint NOT NULL DEFAULT 0,
  object_key     text NOT NULL,
  payload_digest text,
  status         text NOT NULL DEFAULT 'PENDING'
    CHECK (status IN ('PENDING','DONE','FAILED')),
  created_at     timestamptz NOT NULL DEFAULT now(),
  completed_at   timestamptz,
  CONSTRAINT ck_archive_period CHECK (period_to > period_from)
);
CREATE INDEX ix_archive_lookup ON parquet_archive_log(table_name, status, period_to DESC);

-- -----------------------------------------------------------------------------
-- 删除过期月分区（替代 add_retention_policy）
-- 只删「整月都早于 cutoff」的分区；逐月检查归档 DONE 记录，缺则跳过并告警。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_drop_expired_partitions(
  p_table text
) RETURNS SETOF text AS $$
DECLARE
  v_days     integer;
  v_archive  boolean;
  v_cutoff   date;
  v_month    date;
  v_next     date;
  v_name     text;
  v_done     boolean;
  v_i        integer;
BEGIN
  SELECT retention_days, archive_before_delete
    INTO v_days, v_archive
    FROM retention_policies
   WHERE table_name = p_table
     AND strategy = 'DROP_PARTITION' AND enabled;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'no DROP_PARTITION policy for %', p_table;
  END IF;

  v_cutoff := (now() - make_interval(days => v_days))::date;

  -- 从当前月往过去回溯最多 20 年；未整体过期的月份直接跳过。
  FOR v_i IN 0..240 LOOP
    v_month := (date_trunc('month', now())
                - (v_i || ' months')::interval)::date;
    v_next  := (v_month + interval '1 month')::date;
    IF v_next > v_cutoff THEN
      CONTINUE;  -- 该月仍有部分落在保留期内，不得删除
    END IF;

    v_name := format('%s_%s', p_table, to_char(v_month, 'YYYY_MM'));
    IF to_regclass(format('%I.%I', current_schema(), v_name)) IS NULL THEN
      CONTINUE;  -- 分区不存在（可能已删除或从未产生数据）
    END IF;

    IF v_archive THEN
      SELECT EXISTS (
        SELECT 1 FROM parquet_archive_log
         WHERE table_name = p_table
           AND status = 'DONE'
           AND period_from <= v_month::timestamptz
           AND period_to   >= v_next::timestamptz
      ) INTO v_done;
      IF NOT v_done THEN
        RAISE WARNING 'ARCHIVE_REQUIRED_BEFORE_DELETE: % (partition %)', p_table, v_name;
        RETURN NEXT format('SKIP %s: archive not DONE', v_name);
        CONTINUE;
      END IF;
    END IF;

    EXECUTE format('DROP TABLE %I', v_name);
    RETURN NEXT format('DROPPED %s', v_name);
  END LOOP;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 分批 DELETE 普通表（替代 compression/retention 的辅助清理）
-- 这些表不是分区表，ctid 在单表内唯一可安全定位；每批 batch_size 行，
-- 避免大事务、长锁与 WAL 峰值。归档门禁同上。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_prune_plain_rows(
  p_table text
) RETURNS bigint AS $$
DECLARE
  v_days    integer;
  v_col     text;
  v_batch   integer;
  v_archive boolean;
  v_cutoff  timestamptz;
  v_total   bigint := 0;
  v_n       bigint;
  v_done    boolean;
BEGIN
  SELECT retention_days, time_column, batch_size, archive_before_delete
    INTO v_days, v_col, v_batch, v_archive
    FROM retention_policies
   WHERE table_name = p_table
     AND strategy = 'DELETE_ROWS' AND enabled;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'no DELETE_ROWS policy for %', p_table;
  END IF;
  IF to_regclass(format('%I.%I', current_schema(), p_table)) IS NULL THEN
    RAISE WARNING 'table % does not exist, skip', p_table;
    RETURN 0;
  END IF;

  v_cutoff := now() - make_interval(days => v_days);
  IF v_archive THEN
    SELECT EXISTS (
      SELECT 1 FROM parquet_archive_log
       WHERE table_name = p_table
         AND status = 'DONE'
         AND period_to >= v_cutoff
    ) INTO v_done;
    IF NOT v_done THEN
      RAISE WARNING 'ARCHIVE_REQUIRED_BEFORE_DELETE: %', p_table;
      RETURN 0;
    END IF;
  END IF;

  LOOP
    EXECUTE format(
      'WITH doomed AS (SELECT ctid FROM %I WHERE %I < %L LIMIT %s) '
      || 'DELETE FROM %I WHERE ctid IN (SELECT ctid FROM doomed)',
      p_table, v_col, v_cutoff, v_batch, p_table
    );
    GET DIAGNOSTICS v_n = ROW_COUNT;
    v_total := v_total + v_n;
    EXIT WHEN v_n = 0;
  END LOOP;
  RETURN v_total;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 统一调度入口：先预建未来分区，再按策略逐表执行保留。
-- 由 pg_cron 或 Windows 任务计划每月调用；**不自动执行**，需显式部署调度。
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_run_retention() RETURNS SETOF text AS $$
DECLARE
  r   record;
  v_n bigint;
BEGIN
  PERFORM 1 FROM fn_ensure_all_partitions(2);
  FOR r IN SELECT table_name, strategy FROM retention_policies
           WHERE enabled ORDER BY table_name LOOP
    IF r.strategy = 'DROP_PARTITION' THEN
      RETURN QUERY SELECT * FROM fn_drop_expired_partitions(r.table_name);
    ELSE
      v_n := fn_prune_plain_rows(r.table_name);
      RETURN NEXT format('%s: deleted %s rows', r.table_name, v_n);
    END IF;
  END LOOP;
END;
$$ LANGUAGE plpgsql;

-- -----------------------------------------------------------------------------
-- 【运行时断言：client_order_id 幂等未被降级破坏】
-- 降级路径复用主路径 005_trading.sql 建 orders，其 client_order_id 为
-- 全局 UNIQUE（中央 OMS 幂等键）。此处校验该唯一约束确实存在，
-- 防止有人误把 orders 分区化而丢失全局唯一性。
-- -----------------------------------------------------------------------------
DO $$
DECLARE v_count integer;
BEGIN
  IF to_regclass('orders') IS NULL THEN
    RAISE EXCEPTION
      'orders table missing: run migrations/005_trading.sql before fallback/002';
  END IF;
  SELECT count(*) INTO v_count
    FROM pg_constraint con
    JOIN pg_class c ON c.oid = con.conrelid
   WHERE c.relname = 'orders'
     AND con.contype IN ('u','p')
     AND pg_get_constraintdef(con.oid) LIKE '%client_order_id%';
  IF v_count = 0 THEN
    RAISE EXCEPTION
      'IDEMPOTENCY_GUARD: orders.client_order_id UNIQUE constraint is missing';
  END IF;
END $$;
