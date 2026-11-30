-- =============================================================================
-- Nightbrew AI Trading Terminal — Migration 009
-- 文件：009_rls.sql
-- 职责：行级安全与最小权限（DATABASE_SCHEMA.md §5.5）
-- 依赖：005_trading.sql（orders / positions_demo / positions_live）
-- 状态：仅为可执行规格，尚未执行。
-- 编码：UTF-8
-- =============================================================================

ALTER TABLE positions_live ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE positions_demo ENABLE ROW LEVEL SECURITY;

-- 说明：
-- - 应用连接必须使用非 owner 的受限角色（如 nb_app），RLS 策略才会生效；
--   表 owner / 超级用户默认绕过 RLS，不要用它跑应用。
-- - 每次连接由服务端显式执行 SET LOCAL nb.role = '<role>'，并校验身份；
--   **禁止客户端自报角色**。未设置 nb.role 时 current_setting 返回 NULL，
--   策略条件为假，默认拒绝（fail closed），不会泄露 Live 数据。
-- - 角色 / 权限的权威定义见 backend/app/security/rbac.py；此处仅做 DB 层
--   兜底，名称需与应用层在集成阶段对齐后再启用更细粒度的策略。

DROP POLICY IF EXISTS p_orders_app ON orders;
CREATE POLICY p_orders_app ON orders FOR ALL TO PUBLIC
  USING (current_setting('nb.role', true) IN ('ADMIN','OPERATOR','TRADER'))
  WITH CHECK (current_setting('nb.role', true) IN ('ADMIN','OPERATOR','TRADER'));

DROP POLICY IF EXISTS p_positions_live_app ON positions_live;
CREATE POLICY p_positions_live_app ON positions_live FOR ALL TO PUBLIC
  USING (current_setting('nb.role', true) IN ('ADMIN','OPERATOR','TRADER'))
  WITH CHECK (current_setting('nb.role', true) IN ('ADMIN','OPERATOR','TRADER'));

DROP POLICY IF EXISTS p_positions_demo_app ON positions_demo;
CREATE POLICY p_positions_demo_app ON positions_demo FOR ALL TO PUBLIC
  USING (current_setting('nb.role', true) IN ('ADMIN','OPERATOR','TRADER','RESEARCHER'))
  WITH CHECK (current_setting('nb.role', true) IN ('ADMIN','OPERATOR','TRADER'));

-- 最小权限（部署脚本创建 nb_app 后执行，此处仅注释，避免角色不存在导致失败）：
-- REVOKE ALL ON ALL TABLES IN SCHEMA public FROM nb_app;
-- GRANT SELECT, INSERT, UPDATE ON <业务表清单> TO nb_app;
-- REVOKE UPDATE, DELETE ON audit_logs FROM nb_app;
-- audit_logs 的 PUBLIC 权限已在 007_budget_audit.sql 中 REVOKE。
