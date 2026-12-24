-- =============================================================================
-- 演示起点 2 · 第二部分（论文、作者、材料版本与批次冻结）
-- 起点状态：论文 1 的第 2 轮（批次 2）已经 4/4 确认、提交并被管理员受理，随后管理员以
--           “运行环境说明缺少关键软件版本”为由退回。负责人从这里发起新一轮汇交。
--           这对应任务书主流程第 4 步的前半句，后半句由现场演示完成。
-- 执行顺序：01_schema.sql → 02_init_data.sql → 本文件 → 03_views.sql → 05 → 06
-- 说明：本文件在存储过程与触发器导入之前执行，所以直接写历史行不会被
--       “历史记录只读”触发器拦下；审计日志要在这里按触发器的格式补写，
--       做法与 02_init_data.sql 预置“已退回”的第 1 轮时相同。
-- 由 scripts/demo_start.py 自动执行，其中的库名会被替换成该起点的演示库。
-- =============================================================================
USE paper_hj;
SET NAMES utf8mb4;

-- 1) 外部作者赵一鸣完成确认，第 2 轮进度变为 4/4
INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment)
VALUES (2, 4, 'CONFIRMED', '2026-11-22 10:05:00', NULL);
INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, comment, operated_by, operated_at)
VALUES (2, 4, 'CONFIRM', NULL, 'CONFIRMED', NULL, 4, '2026-11-22 10:05:00');
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at)
VALUES (4, 'CONFIRMATION', (SELECT MAX(confirmation_id) FROM confirmation), 'CONFIRMED',
        '批次 2 的确认状态变为 CONFIRMED', '2026-11-22 10:05:00');

-- 2) 负责人提交，管理员受理后填写意见并退回
--    第 2 轮冻结的环境说明是“Ubuntu 22.04 / RTX 4090 / CUDA / PyTorch”，确实没有版本号
INSERT INTO review (batch_id, reviewer_person_id, decider_person_id, submitted_at, accepted_at,
                    decision, comment, decided_at)
VALUES (2, 5, 5, '2026-11-23 09:10:00', '2026-11-23 10:00:00', 'RETURN',
        '运行环境说明虽已填写，但缺少 CUDA 与 PyTorch 等关键软件的版本号，请补充后重新发起确认。',
        '2026-11-23 10:20:00');
UPDATE batch
   SET status = 'RETURNED', ended_at = '2026-11-23 10:20:00', ended_by = 5,
       end_reason = '运行环境说明虽已填写，但缺少 CUDA 与 PyTorch 等关键软件的版本号，请补充后重新发起确认。'
 WHERE batch_id = 2;
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at)
VALUES (5, 'REVIEW', (SELECT MAX(review_id) FROM review), 'RETURN',
        '批次 2 审核结论：RETURN，意见：运行环境说明虽已填写，但缺少 CUDA 与 PyTorch 等关键软件的版本号，请补充后重新发起确认。',
        '2026-11-23 10:20:00');
