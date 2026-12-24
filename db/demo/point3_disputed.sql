-- =============================================================================
-- 演示起点 3 · 第三部分（汇交批次、作者确认与管理员审核）
-- 起点状态：批次 2 仍是 3/4（外部作者赵一鸣未确认），主流程从这里继续。
--           另有一篇对照论文（论文 4），它的第 1 轮（批次 4）已因作者陈浩提出异议而结束，
--           用来在管理员看板上展示“异议人员”一列和按状态筛选；它不参与主流程，也没有材料。
-- 执行顺序：01_schema.sql → 02_init_data.sql → 本文件 → 03_views.sql → 05 → 06
-- 说明：本文件在存储过程与触发器导入之前执行，审计日志按触发器的格式补写。
-- 由 scripts/demo_start.py 自动执行，其中的库名会被替换成该起点的演示库。
-- =============================================================================
USE paper_hj;
SET NAMES utf8mb4;

-- 对照论文：负责人李思远，作者为陈浩（通讯）与张敏
INSERT INTO paper (paper_id, institute_id, owner_person_id, title, abstract, keywords, research_field,
                   venue, submission_status, doi, public_level) VALUES
(4, 1, 1, '演示对照：作者提出异议的汇交',
 '一篇只用于演示“存在异议”状态的对照论文，不参与主流程，也没有上传材料。',
 '对照; 异议', '医学图像处理', '内部技术报告 2026', 'DRAFT', NULL, 'INSTITUTE');
INSERT INTO paper_author (paper_id, person_id, author_order, is_corresponding, affiliation) VALUES
(4, 3, 1, 1, '智能计算研究所'),
(4, 2, 2, 0, '智能计算研究所');

-- 第 1 轮：张敏已确认；陈浩认为结果文件的图表编号与正文不一致，提出异议，本轮随即结束
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(4, 4, 1, 'DISPUTED', 1, '2026-11-27 09:00:00', '2026-11-27 09:00:00', '2026-11-28 15:30:00', 3,
 '结果文件的图表编号与论文正文不一致，请核对图 5 后重新发起确认',
 '演示对照：作者提出异议的汇交',
 '一篇只用于演示“存在异议”状态的对照论文，不参与主流程，也没有上传材料。', 'INSTITUTE', 2);
INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding, author_type, affiliation) VALUES
(4, 3, 1, 1, 'INTERNAL', '智能计算研究所'),
(4, 2, 2, 0, 'INTERNAL', '智能计算研究所');
INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment) VALUES
(4, 2, 'CONFIRMED', '2026-11-27 10:10:00', NULL),
(4, 3, 'DISPUTED', NULL, '结果文件的图表编号与论文正文不一致，请核对图 5 后重新发起确认');
INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, comment, operated_by, operated_at) VALUES
(4, 2, 'CONFIRM', NULL, 'CONFIRMED', NULL, 2, '2026-11-27 10:10:00'),
(4, 3, 'DISPUTE', NULL, 'DISPUTED',
 '结果文件的图表编号与论文正文不一致，请核对图 5 后重新发起确认', 3, '2026-11-28 15:30:00');
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at) VALUES
(1, 'BATCH', 4, 'INITIATE', '发起第 1 轮确认（对照：演示作者提出异议）', '2026-11-27 09:00:00'),
(2, 'CONFIRMATION', (SELECT MAX(confirmation_id) - 1 FROM confirmation), 'CONFIRMED',
 '批次 4 的确认状态变为 CONFIRMED', '2026-11-27 10:10:00'),
(3, 'CONFIRMATION', (SELECT MAX(confirmation_id) FROM confirmation), 'DISPUTED',
 '批次 4 的确认状态变为 DISPUTED，说明：结果文件的图表编号与论文正文不一致，请核对图 5 后重新发起确认',
 '2026-11-28 15:30:00');
