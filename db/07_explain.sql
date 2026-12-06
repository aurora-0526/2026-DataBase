-- =============================================================================
-- 07 执行计划分析（第二阶段）
-- 用法：mysql -u root -p paper_hj < db/07_explain.sql
-- 说明：演示数据量很小，优化器可能选择全表扫描；重点解释“索引为何存在、
--       在数据量增大时如何被使用”，并与 01_schema.sql 中的索引一一对应。
-- =============================================================================
USE paper_hj;

-- -----------------------------------------------------------------------------
-- Q1 论文列表：按“本所 + 负责人”筛选（论文列表页 /papers?owner_id=）
-- 相关索引：idx_paper_inst_owner (institute_id, owner_person_id)
-- -----------------------------------------------------------------------------
EXPLAIN
SELECT p.paper_id, p.title, o.name AS owner_name
FROM paper p
JOIN person o ON o.person_id = p.owner_person_id
WHERE p.institute_id = 1 AND p.owner_person_id = 1;

-- -----------------------------------------------------------------------------
-- Q2 确认进度聚合：某批次的已确认人数（待办、确认页、看板的高频子查询）
-- 相关索引：idx_conf_batch_status (batch_id, status)
-- -----------------------------------------------------------------------------
EXPLAIN
SELECT COUNT(*) AS confirmed
FROM confirmation
WHERE batch_id = 2 AND status = 'CONFIRMED';

-- -----------------------------------------------------------------------------
-- Q3 作者待办：某人仍在进行中的批次（/todo）
-- 相关索引：uk_ba_order 前缀 batch_id、batch_author 主键 (batch_id, person_id)
--           以及 idx_batch_status (status)
-- -----------------------------------------------------------------------------
EXPLAIN
SELECT b.batch_id, b.status
FROM batch b
JOIN batch_author ba ON ba.batch_id = b.batch_id
WHERE ba.person_id = 4 AND b.ended_at IS NULL;

-- -----------------------------------------------------------------------------
-- Q4 实验追溯：结果版本 → 运行 → 实际使用的代码版本（/trace）
-- 相关索引：idx_result_version、experiment_run 主键、material_version 主键
-- -----------------------------------------------------------------------------
EXPLAIN
SELECT er.result_id, r.run_id, mv.file_name
FROM experiment_result er
JOIN experiment_run r ON r.run_id = er.run_id
JOIN material_version mv ON mv.version_id = r.code_version_id
WHERE er.result_version_id = 8;
