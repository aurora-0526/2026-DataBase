-- =============================================================================
-- 02 初始化数据（演示数据）
-- 依赖：01_schema.sql 已执行；本脚本可重复执行（先清空业务表）
-- 说明：口令统一为 123456，以 SHA2('123456',256) 存放；
--       应用层同时兼容 werkzeug 的加盐哈希（见 app/security.py）。
-- =============================================================================
SET NAMES utf8mb4;

SET FOREIGN_KEY_CHECKS = 0;
TRUNCATE TABLE operation_log;
TRUNCATE TABLE access_request_item;
TRUNCATE TABLE access_request;
TRUNCATE TABLE experiment_result;
TRUNCATE TABLE experiment_run;
TRUNCATE TABLE experiment_task;
TRUNCATE TABLE archive;
TRUNCATE TABLE review;
TRUNCATE TABLE confirmation_log;
TRUNCATE TABLE confirmation;
TRUNCATE TABLE batch_run;
TRUNCATE TABLE batch_material;
TRUNCATE TABLE batch_author;
TRUNCATE TABLE batch;
TRUNCATE TABLE material_version;
TRUNCATE TABLE material;
TRUNCATE TABLE paper_author;
TRUNCATE TABLE paper;
TRUNCATE TABLE account_role;
TRUNCATE TABLE role;
TRUNCATE TABLE account;
TRUNCATE TABLE person;
TRUNCATE TABLE institute;
SET FOREIGN_KEY_CHECKS = 1;

-- ---------------------------------------------------------------- 研究所
INSERT INTO institute (institute_id, name, intro, leader_person_id, created_at) VALUES
(1, '智能计算研究所', '面向智能计算、医学影像分析与可信数据治理的研究机构，负责论文成果与原始科研数据的统一汇交、版本留痕和受控共享。', NULL, '2016-03-01 09:00:00');

-- ---------------------------------------------------------------- 人员
INSERT INTO person (person_id, institute_id, name, employee_no, contact, person_type, title_grade, join_date, leave_date, status) VALUES
(1, 1, '李思远', '2019031', 'lisiyuan@example.edu', 'INTERNAL', '副教授',   '2019-09-01', NULL, 'ACTIVE'),
(2, 1, '张敏',   '2020045', 'zhangmin@example.edu',  'INTERNAL', '助理研究员', '2020-09-01', NULL, 'ACTIVE'),
(3, 1, '陈浩',   '2021108', 'chenhao@example.edu',   'INTERNAL', '助理研究员', '2021-09-01', NULL, 'ACTIVE'),
(4, 1, '赵一鸣', 'EXT-0001', 'zhaoyiming@example.edu', 'EXTERNAL', '副教授',   '2026-09-12', NULL, 'ACTIVE'),
(5, 1, '王建国', '2008001', 'wangjianguo@example.edu', 'INTERNAL', '研究员',  '2008-09-01', NULL, 'ACTIVE'),
(6, 1, '刘洋',   'EXT-0002', 'liuyang@example.edu', 'EXTERNAL', '外部数据使用者', '2026-10-01', NULL, 'ACTIVE');

UPDATE institute SET leader_person_id = 1 WHERE institute_id = 1;

-- ---------------------------------------------------------------- 账号
INSERT INTO account (account_id, person_id, login_name, password_hash, status) VALUES
(1, 1, 'lisiyuan',    SHA2('123456', 256), 'ENABLED'),
(2, 2, 'zhangmin',    SHA2('123456', 256), 'ENABLED'),
(3, 3, 'chenhao',     SHA2('123456', 256), 'ENABLED'),
(4, 4, 'zhaoyiming',  SHA2('123456', 256), 'ENABLED'),
(5, 5, 'wangjianguo', SHA2('123456', 256), 'ENABLED'),
(6, 6, 'liuyang',     SHA2('123456', 256), 'ENABLED');

-- ---------------------------------------------------------------- 角色与授权
INSERT INTO role (role_id, role_code, role_name) VALUES
(1, 'ADMIN',        '研究所管理员'),
(2, 'AUTHOR_OWNER', '论文负责人'),
(3, 'CO_AUTHOR',    '共同作者'),
(4, 'MAINTAINER',   '授权维护成员'),
(5, 'DATA_USER',    '数据使用者');

INSERT INTO account_role (account_id, role_id, granted_by, granted_at) VALUES
(1, 2, 5, '2026-09-12 09:00:00'),
(1, 3, 5, '2026-09-12 09:00:00'),
(2, 3, 5, '2026-09-12 09:00:00'),
(3, 3, 5, '2026-09-12 09:00:00'),
(4, 3, 5, '2026-09-12 09:00:00'),
(5, 1, NULL, '2016-03-01 09:00:00'),
(6, 5, 5, '2026-10-01 09:00:00');

-- ---------------------------------------------------------------- 论文与作者
INSERT INTO paper (paper_id, institute_id, owner_person_id, title, abstract, keywords, research_field,
                   venue, submission_status, doi, public_level) VALUES
(1, 1, 1, '面向多模态医学影像的弱监督分割方法研究',
 '针对多模态医学影像标注成本高、跨模态特征异质性强的问题，本文提出一种弱监督分割框架，利用影像级标签与跨模态一致性约束联合学习模态共享表征与模态特有表征，并通过不确定性加权抑制噪声伪标签。',
 '弱监督分割; 多模态; 医学影像', '医学图像处理', 'MICCAI 2026', 'UNDER_REVIEW', '10.0000/demo.2026.001', 'INSTITUTE');

INSERT INTO paper_author (paper_author_id, paper_id, person_id, author_order, is_corresponding, affiliation) VALUES
(1, 1, 1, 1, 1, '智能计算研究所'),
(2, 1, 2, 2, 0, '智能计算研究所'),
(3, 1, 3, 3, 0, '智能计算研究所'),
(4, 1, 4, 4, 0, '清华大学');

-- 注：上面 paper_author_id 为显式值，仅用于演示；正式使用可交由自增。

-- ---------------------------------------------------------------- 材料与版本
INSERT INTO material (material_id, paper_id, material_type, name, description, created_by) VALUES
(1, 1, 'PAPER_DRAFT',      '论文稿',   '投稿与修改过程中的论文稿', 1),
(2, 1, 'CODE',             '代码',     '弱监督分割训练与评估代码', 1),
(3, 1, 'RAW_DATA',         '原始数据', '多模态医学影像原始数据',   1),
(4, 1, 'CONFIG',           '实验配置', '训练配置',                 1),
(5, 1, 'LOG',              '运行日志', '运行日志',                 1),
(6, 1, 'RESULT',           '结果文件', '指标与图表结果',           1);

INSERT INTO material_version (version_id, material_id, version_no, file_name, file_format, file_size,
                              storage_key, sha256, uploader_id, uploaded_at, change_note) VALUES
(1, 1, 1, 'P-2026-001_论文稿_V1.pdf', 'pdf', 3774873, 'P-2026-001_论文稿_V1.pdf',
 'a1f5c9d27b4e8a630f2d9c7b51e84a036d7f9b2c8e4a1f6d3c9b7e2a5f8d1c40', 1, '2026-09-28 14:20:00', '首次汇交版本'),
(2, 1, 2, 'P-2026-001_论文稿_V2.pdf', 'pdf', 4014080, 'P-2026-001_论文稿_V2.pdf',
 'b7e2d4c8a1f6b3d9e5c2a7f4b8d1e6c3a9f2b5d7e4c1a8f3b6d9e2c5a7f1b4d8', 1, '2026-11-19 16:42:00', '按 B1 退回意见补充关键软件版本说明'),
(3, 2, 1, 'segmentation-code_V1.zip', 'zip', 19503513, 'segmentation-code_V1.zip',
 'e8b3d7a1c5f9e2b6d4a8c1f7e3b9d5a2c6f8e1b4d7a9c3f5e2b8d6a1c4f7e93', 1, '2026-11-02 10:18:00', '弱监督分割训练与评估代码'),
(4, 3, 1, 'rawdata_medical_image_V1.zip', 'zip', 2576980377, 'rawdata_medical_image_V1.zip',
 '5d9c2e7a4b1f8d6c3a9e7b2f5c1d8a4e6f3b9c7d2a5e8f1c4b6d9a3e7c2f5b81', 1, '2026-11-05 09:36:00', 'B1 / B2 冻结范围内版本；R1 实际使用'),
(5, 3, 2, 'rawdata_medical_image_V2.zip', 'zip', 2899102924, 'rawdata_medical_image_V2.zip',
 '9a3f6c1e8b4d7a2f5c9e1b6d3a8f4c2e7b5d9a1f6c3e8b4d7a2f5c9e1b6d3a84', 1, '2026-11-22 15:10:00', '标注修正版，B2 冻结后追加，不属于 B2 冻结范围'),
(6, 4, 1, 'train_config_V1.yaml', 'yaml', 3072, 'train_config_V1.yaml',
 'c4a8f2b6d1e9c3a7f5b2d8e4c1a9f6b3d7e2c5a8f1b4d9e6c3a7f2b5d8e1c4a9', 1, '2026-11-05 10:02:00', 'batch size 8, lr 1e-4, epochs 100'),
(7, 5, 1, 'run_R1_train.log', 'log', 1048576, 'run_R1_train.log',
 'f1c4a7e2b5d8f3a6c9e1b4d7a2f5c8e3b6d9a1f4c7e2b5d8a3f6c9e1b4d7a2f5', 1, '2026-11-08 16:05:00', '运行 R1 完整日志'),
(8, 6, 1, 'res_metrics.csv', 'csv', 12288, 'res_metrics.csv',
 '3c8e1b4d7a2f5c9e6b3d8a1f4c7e2b5d9a6f3c8e1b4d7a2f5c9e6b3d8a1f4c7e', 1, '2026-11-08 16:02:00', '消融实验指标汇总，对应论文图 3');

-- ---------------------------------------------------------------- 汇交批次
-- B1：第 1 轮，已被管理员退回（终态）
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(1, 1, 1, 'RETURNED', 1, '2026-10-18 09:30:00', '2026-10-18 09:30:00', '2026-10-21 10:05:00', 5,
 '运行环境说明缺少关键软件版本，请补充 CUDA、PyTorch 版本',
 '面向多模态医学影像的弱监督分割方法研究', '（快照见论文 V1）', 'INSTITUTE', 4);

-- B2：第 2 轮，进行中（待共同作者确认，3/4）
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(2, 1, 2, 'PENDING_AUTHORS', 1, '2026-11-20 09:40:00', '2026-11-20 09:40:00', NULL, NULL, NULL,
 '面向多模态医学影像的弱监督分割方法研究', '（快照见论文 V2）', 'INSTITUTE', 4);

INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding, author_type, affiliation) VALUES
(1, 1, 1, 1, 'INTERNAL', '智能计算研究所'),
(1, 2, 2, 0, 'INTERNAL', '智能计算研究所'),
(1, 3, 3, 0, 'INTERNAL', '智能计算研究所'),
(1, 4, 4, 0, 'EXTERNAL', '清华大学'),
(2, 1, 1, 1, 'INTERNAL', '智能计算研究所'),
(2, 2, 2, 0, 'INTERNAL', '智能计算研究所'),
(2, 3, 3, 0, 'INTERNAL', '智能计算研究所'),
(2, 4, 4, 0, 'EXTERNAL', '清华大学');

INSERT INTO batch_material (batch_id, version_id, material_type_snap) VALUES
(1, 1, 'PAPER_DRAFT'), (1, 3, 'CODE'), (1, 4, 'RAW_DATA'),
(1, 6, 'CONFIG'), (1, 7, 'LOG'), (1, 8, 'RESULT'),
(2, 2, 'PAPER_DRAFT'), (2, 3, 'CODE'), (2, 4, 'RAW_DATA'),
(2, 6, 'CONFIG'), (2, 7, 'LOG'), (2, 8, 'RESULT');

-- ---------------------------------------------------------------- 实验
INSERT INTO experiment_task (task_id, paper_id, purpose, plan, metric, created_by) VALUES
(1, 1, '弱监督分割消融实验',
 '在不同监督强度（10% / 25% / 50% / 75% / 100%）下训练同一网络，比较 Dice 与 HD95，用于论文图 3。',
 'Dice、HD95', 1);

INSERT INTO experiment_run (run_id, task_id, run_no, code_version_id, data_version_id, config_version_id,
                            params_text, hw_env, sw_env, started_at, ended_at, run_status,
                            log_version_id, operator_person_id) VALUES
(1, 1, 1, 3, 4, 6, 'batch size=8, lr=1e-4, epochs=100, 随机种子=2026',
 'NVIDIA RTX 4090 (24 GB)', 'Ubuntu 22.04 / CUDA 12.1 / PyTorch 2.3.0 / Python 3.10.13',
 '2026-11-08 09:12:00', '2026-11-08 15:46:00', 'SUCCESS', 7, 1);

INSERT INTO experiment_result (result_id, run_id, result_version_id, metric_value, figure_no, conclusion) VALUES
(1, 1, 8, 'Dice 0.8712 / HD95 5.74', '论文图 3', '25% 监督强度下达到全监督 94% 的性能');

INSERT INTO batch_run (batch_id, run_id, params_snap, env_snap, code_version_id, data_version_id) VALUES
(2, 1, 'batch size=8, lr=1e-4, epochs=100, 随机种子=2026',
 'Ubuntu 22.04 / RTX 4090 / CUDA 12.1 / PyTorch 2.3.0', 3, 4);

-- ---------------------------------------------------------------- 作者确认
INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment) VALUES
(1, 1, 'CONFIRMED', '2026-10-18 10:12:00', NULL),
(1, 2, 'CONFIRMED', '2026-10-18 14:35:00', NULL),
(1, 3, 'CONFIRMED', '2026-10-19 09:20:00', NULL),
(1, 4, 'CONFIRMED', '2026-10-19 16:48:00', NULL),
(2, 1, 'CONFIRMED', '2026-11-20 10:35:00', NULL),
(2, 2, 'CONFIRMED', '2026-11-20 14:12:00', NULL),
(2, 3, 'CONFIRMED', '2026-11-21 09:08:00', NULL);

INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, comment, operated_by, operated_at) VALUES
(1, 1, 'CONFIRM', NULL, 'CONFIRMED', NULL, 1, '2026-10-18 10:12:00'),
(1, 2, 'CONFIRM', NULL, 'CONFIRMED', NULL, 2, '2026-10-18 14:35:00'),
(1, 3, 'CONFIRM', NULL, 'CONFIRMED', NULL, 3, '2026-10-19 09:20:00'),
(1, 4, 'CONFIRM', NULL, 'CONFIRMED', NULL, 4, '2026-10-19 16:48:00'),
(2, 1, 'CONFIRM', NULL, 'CONFIRMED', NULL, 1, '2026-11-20 10:35:00'),
(2, 2, 'CONFIRM', NULL, 'CONFIRMED', NULL, 2, '2026-11-20 14:12:00'),
(2, 3, 'CONFIRM', NULL, 'CONFIRMED', NULL, 3, '2026-11-21 09:08:00');

-- ---------------------------------------------------------------- 审核
-- B1 已退回：提交 → 受理 → 退回
INSERT INTO review (review_id, batch_id, reviewer_person_id, submitted_at, accepted_at, decision, comment, decided_at) VALUES
(1, 1, 5, '2026-10-19 17:42:00', '2026-10-20 09:10:00', 'RETURN',
 '运行环境说明缺少关键软件版本，请补充 CUDA、PyTorch 版本', '2026-10-21 10:05:00');

-- ---------------------------------------------------------------- 共享授权
-- 已批准的申请：代码 V1
INSERT INTO access_request (request_id, applicant_person_id, paper_id, reason, status,
                            reviewer_person_id, reviewed_at, comment, created_at) VALUES
(1, 6, 1, '复现论文图 3 的预处理流程', 'APPROVED', 5, '2026-11-10 15:20:00', '仅授权代码版本，不含原始数据', '2026-11-09 11:02:00');

INSERT INTO access_request_item (request_id, version_id, granted, valid_until) VALUES
(1, 3, 1, NULL);

-- 待审批的申请：原始数据 V2（B2 冻结后新增，不属于本轮送审内容）
INSERT INTO access_request (request_id, applicant_person_id, paper_id, reason, status,
                            reviewer_person_id, reviewed_at, comment, created_at) VALUES
(2, 6, 1, '复现论文图 3 的预处理流程；V2 为标注修正版，实验 R1 使用的是 V1', 'PENDING', NULL, NULL, NULL, '2026-11-24 10:18:00');

INSERT INTO access_request_item (request_id, version_id, granted, valid_until) VALUES
(2, 5, 0, NULL);

-- ---------------------------------------------------------------- 审计
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at) VALUES
(1, 'BATCH', 1, 'INITIATE', '发起第 1 轮确认，冻结论文 V1 与材料 V1', '2026-10-18 09:30:00'),
(5, 'REVIEW', 1, 'RETURN', '退回修改：补充关键软件版本', '2026-10-21 10:05:00'),
(1, 'BATCH', 2, 'INITIATE', '按退回意见补充后发起第 2 轮确认，冻结论文 V2', '2026-11-20 09:40:00'),
(1, 'MATERIAL_VERSION', 5, 'CREATE', '新增原始数据 V2（标注修正）', '2026-11-22 15:10:00'),
(5, 'ACCESS_REQUEST', 1, 'APPROVE', '批准代码 V1 的访问申请', '2026-11-10 15:20:00');
