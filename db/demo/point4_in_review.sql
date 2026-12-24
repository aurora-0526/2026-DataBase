-- =============================================================================
-- 演示起点 4 · 第四部分（存储过程、事务并发、触发器审计）
-- 起点状态：批次 2 仍是 3/4，用来演示“未全员确认时直接调用被拒绝”。
--           另有一篇对照论文（论文 5），它的第 1 轮（批次 5）冻结内容完整（稿件、代码、
--           数据、配置、日志、结果各一个版本，以及一次关联这些版本的运行），已全员确认、
--           已提交、已受理，处于“审核中”且尚未作出结论，可以在 MySQL 客户端里直接 CALL。
-- 执行顺序：01_schema.sql → 02_init_data.sql → 本文件 → 03_views.sql → 05 → 06
-- 说明：本文件在存储过程与触发器导入之前执行，审计日志按触发器的格式补写。
--       预置材料版本的文件本体由 scripts/demo_start.py 生成占位文件。
-- 由 scripts/demo_start.py 自动执行，其中的库名会被替换成该起点的演示库。
-- =============================================================================
USE paper_hj;
SET NAMES utf8mb4;

-- 对照论文：负责人李思远，作者为李思远（通讯）与陈浩
INSERT INTO paper (paper_id, institute_id, owner_person_id, title, abstract, keywords, research_field,
                   venue, submission_status, doi, public_level) VALUES
(5, 1, 1, '演示对照：处于审核中的汇交批次',
 '一篇只用于在数据库客户端里直接调用存储过程的对照论文：批次已受理，尚未作出审核结论。',
 '对照; 审核中', '医学图像处理', '内部技术报告 2026', 'DRAFT', NULL, 'INSTITUTE');
INSERT INTO paper_author (paper_id, person_id, author_order, is_corresponding, affiliation) VALUES
(5, 1, 1, 1, '智能计算研究所'),
(5, 3, 2, 0, '智能计算研究所');

-- 六类材料各一个版本，版本号为 12 至 17
INSERT INTO material (material_id, paper_id, material_type, name, description, created_by) VALUES
(10, 5, 'PAPER_DRAFT', '论文稿',   '对照论文稿件',           1),
(11, 5, 'CODE',        '代码',     '对照实验的评估代码',     1),
(12, 5, 'RAW_DATA',    '原始数据', '对照实验使用的影像数据', 1),
(13, 5, 'CONFIG',      '实验配置', '对照实验的训练配置',     1),
(14, 5, 'LOG',         '运行日志', '对照实验的运行日志',     1),
(15, 5, 'RESULT',      '结果文件', '对照实验的指标汇总',     1);
INSERT INTO material_version (version_id, material_id, version_no, file_name, file_format, file_size,
                              storage_key, sha256, uploader_id, uploaded_at, change_note) VALUES
(12, 10, 1, 'contrast_paper_draft_V1.pdf',   'pdf',  1200166,  'contrast_paper_draft_V1.pdf',
 '89f448402250006e5625791b9896174f7ac1a9ca7a972e7c0136c5708f0b35b5', 1, '2026-11-27 09:30:00', '对照论文首次汇交版本'),
(13, 11, 1, 'contrast_eval_code_V1.zip',     'zip',  2044723,  'contrast_eval_code_V1.zip',
 'e2484ed186a0df8bcc60d9523a77296994c84fc476ff1aa9b724673fba531bc2', 1, '2026-11-27 09:35:00', '对照实验的评估代码'),
(14, 12, 1, 'contrast_rawdata_V1.zip',       'zip',  31457280, 'contrast_rawdata_V1.zip',
 '88768150381ab19297ca5729af4d4173e6bd723505ae80aecba1e325697a7de3', 1, '2026-11-27 09:40:00', '对照实验数据'),
(15, 13, 1, 'contrast_train_config_V1.yaml', 'yaml', 2048,      'contrast_train_config_V1.yaml',
 'd4e3692128c41ad88a97880232efbc51bc1fd5f62b506147ac0babde3c16ae1f', 1, '2026-11-27 09:45:00', '对照实验配置'),
(16, 14, 1, 'contrast_run_R1.log',           'log',  524288,    'contrast_run_R1.log',
 '8d799a6754b2ef94f225e76950afddaa68abf7935d0a1605a8c2b23489770f1b', 1, '2026-11-27 10:00:00', '对照实验运行日志'),
(17, 15, 1, 'contrast_res_metrics.csv',      'csv',  4096,      'contrast_res_metrics.csv',
 '078c7aa3c9f592818eae7227b55d434dc735c8a6fdb8c8cfc48becb3233ce5c8', 1, '2026-11-27 10:05:00', '对照实验指标汇总');

-- 一次完整登记的运行及其结果；稿件 V1（版本 12）引用结果 #2
INSERT INTO experiment_task (task_id, paper_id, purpose, plan, metric, created_by) VALUES
(2, 5, '对照实验：分割指标复核', '用同一评估脚本重算 Dice 与 HD95，核对论文中的指标数值。', 'Dice、HD95', 1);
INSERT INTO experiment_run (run_id, task_id, run_no, code_version_id, data_version_id, config_version_id,
                            params_text, hw_env, sw_env, started_at, ended_at, run_status,
                            log_version_id, operator_person_id) VALUES
(2, 2, 1, 13, 14, 15, 'batch size=16, lr=1e-4, 随机种子=2026',
 'NVIDIA RTX 4090 (24 GB)', 'Ubuntu 22.04 / CUDA 12.1 / PyTorch 2.3.0 / Python 3.10.13',
 '2026-11-27 13:00:00', '2026-11-27 13:40:00', 'SUCCESS', 16, 1);
INSERT INTO experiment_result (result_id, run_id, result_version_id, metric_value, figure_no, conclusion) VALUES
(2, 2, 17, 'Dice 0.8695 / HD95 5.81', '论文图 5', '复核结果与论文表 2 一致');
INSERT INTO paper_version_result (paper_version_id, result_id, figure_no, conclusion) VALUES
(12, 2, '论文图 5', '复核结果与论文表 2 一致');

-- 第 1 轮：冻结以上内容；两位作者都已确认；负责人已提交；管理员已受理，尚未作出结论
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(5, 5, 1, 'IN_REVIEW', 1, '2026-11-27 14:00:00', '2026-11-27 14:00:00', NULL, NULL, NULL,
 '演示对照：处于审核中的汇交批次',
 '一篇只用于在数据库客户端里直接调用存储过程的对照论文：批次已受理，尚未作出审核结论。',
 'INSTITUTE', 2);
INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding, author_type, affiliation) VALUES
(5, 1, 1, 1, 'INTERNAL', '智能计算研究所'),
(5, 3, 2, 0, 'INTERNAL', '智能计算研究所');
INSERT INTO batch_material (batch_id, version_id, material_type_snap) VALUES
(5, 12, 'PAPER_DRAFT'), (5, 13, 'CODE'), (5, 14, 'RAW_DATA'),
(5, 15, 'CONFIG'), (5, 16, 'LOG'), (5, 17, 'RESULT');
INSERT INTO batch_run (batch_id, run_id, params_snap, env_snap) VALUES
(5, 2, 'batch size=16, lr=1e-4, 随机种子=2026',
 'NVIDIA RTX 4090 (24 GB) / Ubuntu 22.04 / CUDA 12.1 / PyTorch 2.3.0 / Python 3.10.13');
INSERT INTO batch_result (batch_id, paper_version_id, result_id, figure_no, conclusion) VALUES
(5, 12, 2, '论文图 5', '复核结果与论文表 2 一致');
INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment) VALUES
(5, 1, 'CONFIRMED', '2026-11-27 14:20:00', NULL),
(5, 3, 'CONFIRMED', '2026-11-27 15:05:00', NULL);
INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, comment, operated_by, operated_at) VALUES
(5, 1, 'CONFIRM', NULL, 'CONFIRMED', NULL, 1, '2026-11-27 14:20:00'),
(5, 3, 'CONFIRM', NULL, 'CONFIRMED', NULL, 3, '2026-11-27 15:05:00');
INSERT INTO review (batch_id, reviewer_person_id, decider_person_id, submitted_at, accepted_at,
                    decision, comment, decided_at) VALUES
(5, 5, NULL, '2026-11-27 16:00:00', '2026-11-27 16:30:00', NULL, NULL, NULL);

-- 审计日志：六次新增版本、一次发起、两次确认（受理与提交不写审计，与触发器保持一致）
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at) VALUES
(1, 'MATERIAL_VERSION', 12, 'CREATE', '材料 10 新增版本 V1，文件：contrast_paper_draft_V1.pdf',   '2026-11-27 09:30:00'),
(1, 'MATERIAL_VERSION', 13, 'CREATE', '材料 11 新增版本 V1，文件：contrast_eval_code_V1.zip',     '2026-11-27 09:35:00'),
(1, 'MATERIAL_VERSION', 14, 'CREATE', '材料 12 新增版本 V1，文件：contrast_rawdata_V1.zip',       '2026-11-27 09:40:00'),
(1, 'MATERIAL_VERSION', 15, 'CREATE', '材料 13 新增版本 V1，文件：contrast_train_config_V1.yaml', '2026-11-27 09:45:00'),
(1, 'MATERIAL_VERSION', 16, 'CREATE', '材料 14 新增版本 V1，文件：contrast_run_R1.log',           '2026-11-27 10:00:00'),
(1, 'MATERIAL_VERSION', 17, 'CREATE', '材料 15 新增版本 V1，文件：contrast_res_metrics.csv',      '2026-11-27 10:05:00'),
(1, 'BATCH', 5, 'INITIATE', '发起第 1 轮确认（对照：演示直接调用存储过程）', '2026-11-27 14:00:00'),
(1, 'CONFIRMATION', (SELECT MAX(confirmation_id) - 1 FROM confirmation), 'CONFIRMED', '批次 5 的确认状态变为 CONFIRMED', '2026-11-27 14:20:00'),
(3, 'CONFIRMATION', (SELECT MAX(confirmation_id) FROM confirmation), 'CONFIRMED', '批次 5 的确认状态变为 CONFIRMED', '2026-11-27 15:05:00');
