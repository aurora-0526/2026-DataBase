-- =============================================================================
-- 02 初始化数据（演示数据）
-- 依赖：01_schema.sql 已执行；本脚本可重复执行（先清空业务表）
-- 说明：口令统一为 123456，以 werkzeug 加盐哈希（scrypt）存放，与 /people/new 保持一致；
--       哈希由 werkzeug.security.generate_password_hash 生成，校验见 app/security.py。
-- =============================================================================
USE paper_hj;
SET NAMES utf8mb4;

SET FOREIGN_KEY_CHECKS = 0;
TRUNCATE TABLE batch_result;
TRUNCATE TABLE paper_version_result;
TRUNCATE TABLE paper_maintainer;
TRUNCATE TABLE operation_log;
TRUNCATE TABLE download_log;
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
(1, '智能计算研究所', '面向智能计算、医学影像分析与可信数据治理的研究机构，负责论文成果与原始科研数据的统一汇交、版本留痕和受控共享。', NULL, '2016-03-01 09:00:00'),
(2, '数据科学研究所', '面向数据治理与可信共享的研究机构；与智能计算研究所互为对照，用于验证跨研究所的数据隔离与越权访问控制。', NULL, '2018-05-01 09:00:00');

-- ---------------------------------------------------------------- 人员
INSERT INTO person (person_id, institute_id, name, employee_no, contact, person_type, title_grade, join_date, leave_date, status) VALUES
(1, 1, '李思远', '2019031', 'lisiyuan@example.edu', 'INTERNAL', '副教授',   '2019-09-01', NULL, 'ACTIVE'),
(2, 1, '张敏',   '2020045', 'zhangmin@example.edu',  'INTERNAL', '助理研究员', '2020-09-01', NULL, 'ACTIVE'),
(3, 1, '陈浩',   '2021108', 'chenhao@example.edu',   'INTERNAL', '助理研究员', '2021-09-01', NULL, 'ACTIVE'),
(4, 1, '赵一鸣', 'EXT-0001', 'zhaoyiming@example.edu', 'EXTERNAL', '副教授',   '2026-09-12', NULL, 'ACTIVE'),
(5, 1, '王建国', '2008001', 'wangjianguo@example.edu', 'INTERNAL', '研究员',  '2008-09-01', NULL, 'ACTIVE'),
(6, 1, '刘洋',   'EXT-0002', 'liuyang@example.edu', 'EXTERNAL', '外部数据使用者', '2026-10-01', NULL, 'ACTIVE'),
(7, 2, '孙立',   '2015022', 'sunli@example.edu',    'INTERNAL', '研究员',   '2015-09-01', NULL, 'ACTIVE'),
(8, 2, '周敏',   '2019007', 'zhoumin@example.edu',  'INTERNAL', '副教授',   '2019-09-01', NULL, 'ACTIVE'),
(9, 2, '吴迪',   '2022053', 'wudi@example.edu',     'INTERNAL', '博士研究生', '2022-09-01', NULL, 'ACTIVE');

UPDATE institute SET leader_person_id = 1 WHERE institute_id = 1;
UPDATE institute SET leader_person_id = 7 WHERE institute_id = 2;

-- ---------------------------------------------------------------- 账号
INSERT INTO account (account_id, person_id, login_name, password_hash, status) VALUES
(1, 1, 'lisiyuan',    'scrypt:32768:8:1$lAZ13GKDjtbLNpA4$fe0d3b9c427994b961b93cfc404da6fd84cadd8c8c646cb74520ee92c071167a5696845d55acc41c47b402b74ae0518bd6b4d85ca49527ed84893c59db8dbf14', 'ENABLED'),
(2, 2, 'zhangmin',    'scrypt:32768:8:1$1nipkmFxXkG3Prvn$5d04b189c3056843dfaa967e1de82fc542d4be129cdb3985eb0f31fcd46f1fb01da9ad369a260440f3ab9ba8d484aac24398dcfe5e4d9836b58963ebe2a1b9d6', 'ENABLED'),
(3, 3, 'chenhao',     'scrypt:32768:8:1$hM5YMjFm4VuZfb7D$1ee94b9453073a3657d0c0857fb38b19394d724cd77ddf546225280d2bc077adbe9031db7b8aa2688153b17223eb07feae68107c386e83967e4d365e1c7fcd4e', 'ENABLED'),
(4, 4, 'zhaoyiming',  'scrypt:32768:8:1$pzeFgd4PUCgULpbm$813795de3518554ccfb05916187c6d66d97e87da5a04ac27102e6f6c009c509fdda3ce2c7bb6ec398c67d47bfed40da2d8610a5556c42376f1dcc2f2f61da4e0', 'ENABLED'),
(5, 5, 'wangjianguo', 'scrypt:32768:8:1$SdM6UgotJlgxsevP$82e7fb34ae56cd9d1a304d986529d66fc90992f479e3b75cc2dfed676ebd4ca82be351a215391bb3d83824c753111c06c71a1b99bb83362b9e6addc77eadc1bb', 'ENABLED'),
(6, 6, 'liuyang',     'scrypt:32768:8:1$lKeH5KGpx6b0z2XY$40134c9da2997bf29147a7570bd5d3cb9563e5761aab3c28e14c720efb15ee2971afb8f7d68b6f60e2937824eae465340704aae963f42b0008e509bc267e038b', 'ENABLED'),
(7, 7, 'sunli',       'scrypt:32768:8:1$QV20vWnqAOkrNw5o$201a073427df3199dceaa6fc5fb92ed178711a06be6b677717f6a2835cd8bd7b4a837b9d4fb88adf496331e3f383eae71e3ed2c8c9f84d3e001274c7df3d64a0', 'ENABLED'),
(8, 8, 'zhoumin',     'scrypt:32768:8:1$A1c97OAulkTHHXo0$061d04d203ddaf950f1c92c9a87cc4cff6d036684c38a5c376bd22d4b4ac1238899b6e4dfb525fb1cb37cb77f843a0de52b7dab38f289a2015b1fd1cd3df7965', 'ENABLED'),
(9, 9, 'wudi',        'scrypt:32768:8:1$tb78nSf5UcY9FKCw$dd630f9967cecee13ed3884c92d1e57c2352e865af5fc2b4f0ce62af1917dafb92f9c9bad7a06e0c27acea4f73f8b9a07afc6372f29c1bdec4a00bb54d4283ab', 'ENABLED');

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
(6, 5, 5, '2026-10-01 09:00:00'),
(7, 1, NULL, '2018-05-01 09:00:00'),
(8, 2, 7, '2019-09-01 09:00:00'),
(8, 3, 7, '2019-09-01 09:00:00'),
(9, 3, 7, '2022-09-01 09:00:00');

-- ---------------------------------------------------------------- 论文与作者
INSERT INTO paper (paper_id, institute_id, owner_person_id, title, abstract, keywords, research_field,
                   venue, submission_status, doi, public_level) VALUES
(1, 1, 1, '面向多模态医学影像的弱监督分割方法研究',
 '针对多模态医学影像标注成本高、跨模态特征异质性强的问题，本文提出一种弱监督分割框架，利用影像级标签与跨模态一致性约束联合学习模态共享表征与模态特有表征，并通过不确定性加权抑制噪声伪标签。',
 '弱监督分割; 多模态; 医学影像', '医学图像处理', 'MICCAI 2026', 'UNDER_REVIEW', '10.0000/demo.2026.001', 'INSTITUTE'),
-- 对照项目：属第二研究所，公开级别 PROJECT，用于验证跨所隔离与越权访问
(2, 2, 8, '跨机构科研数据可信共享机制研究',
 '研究跨机构科研数据在最小必要授权下的可信共享机制，提出以材料版本为授权粒度的访问控制模型，并给出跨所协作时的审计与撤销方案。',
 '数据共享; 访问控制; 审计', '数据治理', 'Journal of Data Science 2026', 'UNDER_REVIEW', '10.0000/demo.2026.002', 'PROJECT'),
-- 公开级别对照：PUBLIC，任何账号可按公开范围下载
(3, 1, 1, '科研数据治理实践指南（公开版）',
 '面向研究所内部的数据治理实践汇编，作为公开级别的对照材料，用于验证"获准公开即可下载"的访问规则。',
 '数据治理; 实践指南', '数据治理', '内部技术报告 2026', 'PUBLISHED', '10.0000/demo.2026.003', 'PUBLIC');

INSERT INTO paper_author (paper_author_id, paper_id, person_id, author_order, is_corresponding, affiliation) VALUES
(1, 1, 1, 1, 1, '智能计算研究所'),
(2, 1, 2, 2, 0, '智能计算研究所'),
(3, 1, 3, 3, 0, '智能计算研究所'),
(4, 1, 4, 4, 0, '清华大学'),
(5, 2, 8, 1, 1, '数据科学研究所'),
(6, 2, 9, 2, 0, '数据科学研究所'),
(7, 3, 1, 1, 1, '智能计算研究所');

-- 注：上面 paper_author_id 为显式值，仅用于演示；正式使用可交由自增。

-- ---------------------------------------------------------------- 材料与版本
INSERT INTO material (material_id, paper_id, material_type, name, description, created_by) VALUES
(1, 1, 'PAPER_DRAFT',      '论文稿',   '投稿与修改过程中的论文稿', 1),
(2, 1, 'CODE',             '代码',     '弱监督分割训练与评估代码', 1),
(3, 1, 'RAW_DATA',         '原始数据', '多模态医学影像原始数据',   1),
(4, 1, 'CONFIG',           '实验配置', '训练配置',                 1),
(5, 1, 'LOG',              '运行日志', '运行日志',                 1),
(6, 1, 'RESULT',           '结果文件', '指标与图表结果',           1),
(7, 2, 'PAPER_DRAFT',      '论文稿',   '跨机构共享机制研究论文稿', 8),
(8, 2, 'RAW_DATA',         '原始数据', '跨机构问卷与日志数据',     8),
(9, 3, 'PAPER_FINAL',      '最终发表稿', '公开版技术报告全文',     1);

INSERT INTO material_version (version_id, material_id, version_no, file_name, file_format, file_size,
                              storage_key, sha256, uploader_id, uploaded_at, change_note) VALUES
(1, 1, 1, 'P-2026-001_论文稿_V1.pdf', 'pdf', 3774873, 'P-2026-001_论文稿_V1.pdf',
 'a1f5c9d27b4e8a630f2d9c7b51e84a036d7f9b2c8e4a1f6d3c9b7e2a5f8d1c40', 1, '2026-09-28 14:20:00', '首次汇交版本'),
(2, 1, 2, 'P-2026-001_论文稿_V2.pdf', 'pdf', 4014080, 'P-2026-001_论文稿_V2.pdf',
 'b7e2d4c8a1f6b3d9e5c2a7f4b8d1e6c3a9f2b5d7e4c1a8f3b6d9e2c5a7f1b4d8', 1, '2026-11-19 16:42:00', '按 B1 退回意见补充实验环境说明'),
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
 '3c8e1b4d7a2f5c9e6b3d8a1f4c7e2b5d9a6f3c8e1b4d7a2f5c9e6b3d8a1f4c7e', 1, '2026-11-08 16:02:00', '消融实验指标汇总，对应论文图 3'),
(9, 7, 1, 'P-2026-002_论文稿_V1.pdf', 'pdf', 1887436, 'P-2026-002_论文稿_V1.pdf',
 'd2b6f8a3c1e5d9b7a4f2c8e6d1b9a5f3c7e2d8b4a6f1c9e5d3b7a2f8c4e6d1b9', 8, '2026-11-25 10:00:00', '首次汇交版本（第二研究所）'),
(10, 8, 1, 'rawdata_cross_org_V1.zip', 'zip', 52428800, 'rawdata_cross_org_V1.zip',
 '7e1c9a5f3d8b2a6c4e1f7b9d3a5c8e2f6b4d1a9c7e5f3b8d2a6c4e1f9b7d5a3c', 8, '2026-11-25 10:20:00', '跨机构问卷与访问日志（未公开）'),
(11, 9, 1, 'data_governance_guide_V1.pdf', 'pdf', 524288, 'data_governance_guide_V1.pdf',
 'b4d8f2a6c1e9b5d7a3f8c2e6b1d9a4f7c3e8b5d2a6f1c9e4b7d3a8f5c2e6b1d9', 1, '2026-11-28 09:15:00', '公开版技术报告');

-- ---------------------------------------------------------------- 汇交批次
-- B1：第 1 轮，已被管理员退回（终态）
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(1, 1, 1, 'RETURNED', 1, '2026-11-10 09:30:00', '2026-11-10 09:30:00', '2026-11-13 10:05:00', 5,
 '请补充操作系统版本和显卡型号',
 '面向多模态医学影像的弱监督分割方法研究', '（快照见论文 V1）', 'INSTITUTE', 4);

-- B2：第 2 轮，进行中（待共同作者确认，3/4）
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(2, 1, 2, 'PENDING_AUTHORS', 1, '2026-11-20 09:40:00', '2026-11-20 09:40:00', NULL, NULL, NULL,
 '面向多模态医学影像的弱监督分割方法研究', '（快照见论文 V2）', 'INSTITUTE', 4);

-- B3：第二研究所论文的第 1 轮，进行中（1/2）；用于验证跨所隔离与看板筛选
INSERT INTO batch (batch_id, paper_id, round_no, status, initiator_person_id, created_at, initiated_at,
                   ended_at, ended_by, end_reason, snap_title, snap_abstract, snap_public_level, snap_author_count) VALUES
(3, 2, 1, 'PENDING_AUTHORS', 8, '2026-11-26 09:00:00', '2026-11-26 09:00:00', NULL, NULL, NULL,
 '跨机构科研数据可信共享机制研究', '（快照见论文 V1）', 'PROJECT', 2);

INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding, author_type, affiliation) VALUES
(1, 1, 1, 1, 'INTERNAL', '智能计算研究所'),
(1, 2, 2, 0, 'INTERNAL', '智能计算研究所'),
(1, 3, 3, 0, 'INTERNAL', '智能计算研究所'),
(1, 4, 4, 0, 'EXTERNAL', '清华大学'),
(2, 1, 1, 1, 'INTERNAL', '智能计算研究所'),
(2, 2, 2, 0, 'INTERNAL', '智能计算研究所'),
(2, 3, 3, 0, 'INTERNAL', '智能计算研究所'),
(2, 4, 4, 0, 'EXTERNAL', '清华大学'),
(3, 8, 1, 1, 'INTERNAL', '数据科学研究所'),
(3, 9, 2, 0, 'INTERNAL', '数据科学研究所');

INSERT INTO batch_material (batch_id, version_id, material_type_snap) VALUES
(1, 1, 'PAPER_DRAFT'), (1, 3, 'CODE'), (1, 4, 'RAW_DATA'),
(1, 6, 'CONFIG'), (1, 7, 'LOG'), (1, 8, 'RESULT'),
(2, 2, 'PAPER_DRAFT'), (2, 3, 'CODE'), (2, 4, 'RAW_DATA'),
(2, 6, 'CONFIG'), (2, 7, 'LOG'), (2, 8, 'RESULT'),
(3, 9, 'PAPER_DRAFT'), (3, 10, 'RAW_DATA');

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

INSERT INTO batch_run (batch_id, run_id, params_snap, env_snap) VALUES
(1, 1, 'batch size=8, lr=1e-4, epochs=100, 随机种子=2026',
 'Ubuntu / RTX 4090 / CUDA / PyTorch'),
(2, 1, 'batch size=8, lr=1e-4, epochs=100, 随机种子=2026',
 'Ubuntu 22.04 / RTX 4090 / CUDA / PyTorch');

INSERT INTO paper_version_result (paper_version_id,result_id,figure_no,conclusion)
SELECT v.version_id, r.result_id, r.figure_no, r.conclusion FROM experiment_result r
JOIN material_version v ON v.version_id IN (1,2) WHERE r.result_id=1;
INSERT INTO batch_result (batch_id,paper_version_id,result_id,figure_no,conclusion)
SELECT bm.batch_id,pv.paper_version_id,pv.result_id,pv.figure_no,pv.conclusion
FROM batch_material bm JOIN paper_version_result pv ON pv.paper_version_id=bm.version_id;

-- ---------------------------------------------------------------- 作者确认
INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment) VALUES
(1, 1, 'CONFIRMED', '2026-11-10 10:12:00', NULL),
(1, 2, 'CONFIRMED', '2026-11-10 14:35:00', NULL),
(1, 3, 'CONFIRMED', '2026-11-11 09:20:00', NULL),
(1, 4, 'CONFIRMED', '2026-11-11 16:48:00', NULL),
(2, 1, 'CONFIRMED', '2026-11-20 10:35:00', NULL),
(2, 2, 'CONFIRMED', '2026-11-20 14:12:00', NULL),
(2, 3, 'CONFIRMED', '2026-11-21 09:08:00', NULL),
(3, 8, 'CONFIRMED', '2026-11-26 10:20:00', NULL);

INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, comment, operated_by, operated_at) VALUES
(1, 1, 'CONFIRM', NULL, 'CONFIRMED', NULL, 1, '2026-11-10 10:12:00'),
(1, 2, 'CONFIRM', NULL, 'CONFIRMED', NULL, 2, '2026-11-10 14:35:00'),
(1, 3, 'CONFIRM', NULL, 'CONFIRMED', NULL, 3, '2026-11-11 09:20:00'),
(1, 4, 'CONFIRM', NULL, 'CONFIRMED', NULL, 4, '2026-11-11 16:48:00'),
(2, 1, 'CONFIRM', NULL, 'CONFIRMED', NULL, 1, '2026-11-20 10:35:00'),
(2, 2, 'CONFIRM', NULL, 'CONFIRMED', NULL, 2, '2026-11-20 14:12:00'),
(2, 3, 'CONFIRM', NULL, 'CONFIRMED', NULL, 3, '2026-11-21 09:08:00'),
(3, 8, 'CONFIRM', NULL, 'CONFIRMED', NULL, 8, '2026-11-26 10:20:00');

-- ---------------------------------------------------------------- 审核
-- B1 已退回：提交 → 受理 → 退回
INSERT INTO review (review_id, batch_id, reviewer_person_id, decider_person_id, submitted_at, accepted_at, decision, comment, decided_at) VALUES
(1, 1, 5, 5, '2026-11-11 17:42:00', '2026-11-12 09:10:00', 'RETURN',
 '请补充操作系统版本和显卡型号', '2026-11-13 10:05:00');

-- ---------------------------------------------------------------- 共享授权
-- 已批准的申请：代码 V1，初始化后 30 天有效
INSERT INTO access_request (request_id, applicant_person_id, paper_id, reason, status,
                            reviewer_person_id, reviewed_at, comment, created_at) VALUES
(1, 6, 1, '复现论文图 3 的预处理流程', 'APPROVED', 5, '2026-11-10 15:20:00', '仅授权代码版本，不含原始数据', '2026-11-09 11:02:00');

INSERT INTO access_request_item (request_id, version_id, granted, valid_until) VALUES
(1, 3, 1, DATE_ADD(CURDATE(), INTERVAL 30 DAY));

-- 待审批的申请：原始数据 V2（B2 冻结后新增，不属于本轮送审内容）
INSERT INTO access_request (request_id, applicant_person_id, paper_id, reason, status,
                            reviewer_person_id, reviewed_at, comment, created_at) VALUES
(2, 6, 1, '复现论文图 3 的预处理流程；V2 为标注修正版，实验 R1 使用的是 V1', 'PENDING', NULL, NULL, NULL, '2026-11-24 10:18:00');

INSERT INTO access_request_item (request_id, version_id, granted, valid_until) VALUES
(2, 5, 0, NULL);

-- 已批准但已过有效期的申请 → 下载应被拒绝（验证有效期）
INSERT INTO access_request (request_id, applicant_person_id, paper_id, reason, status,
                            reviewer_person_id, reviewed_at, comment, created_at) VALUES
(3, 6, 1, '补充实验需要论文稿 V2 做版本对照', 'APPROVED', 5, '2026-11-26 10:00:00', '限 4 天，供对照使用', '2026-11-25 16:30:00');

INSERT INTO access_request_item (request_id, version_id, granted, valid_until) VALUES
(3, 2, 1, '2026-11-30');

-- 已批准后被管理员撤销的申请 → 下载应被拒绝（验证撤销）
INSERT INTO access_request (request_id, applicant_person_id, paper_id, reason, status,
                            reviewer_person_id, reviewed_at, comment, revoked_at, revoked_by, created_at) VALUES
(4, 6, 1, '核对结果文件中的指标数值', 'REVOKED', 5, '2026-12-01 09:30:00', '授权已随项目结题撤销',
 '2026-12-03 10:00:00', 5, '2026-11-30 14:10:00');

INSERT INTO access_request_item (request_id, version_id, granted, valid_until) VALUES
(4, 8, 1, '2026-12-31');

-- ---------------------------------------------------------------- 下载日志（下载统计来源）
INSERT INTO download_log (version_id, person_id, request_id, ip_addr, downloaded_at) VALUES
(3, 6, 1, '127.0.0.1', '2026-11-10 15:30:00'),
(3, 6, 1, '127.0.0.1', '2026-11-12 09:05:00'),
(8, 6, 4, '127.0.0.1', '2026-12-02 11:15:00');

-- ---------------------------------------------------------------- 审计
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at) VALUES
(1, 'BATCH', 1, 'INITIATE', '发起第 1 轮确认，冻结论文 V1 与材料 V1', '2026-11-10 09:30:00'),
(5, 'REVIEW', 1, 'RETURN', '退回修改：补充操作系统版本和显卡型号', '2026-11-13 10:05:00'),
(1, 'BATCH', 2, 'INITIATE', '按退回意见补充后发起第 2 轮确认，冻结论文 V2', '2026-11-20 09:40:00'),
(1, 'MATERIAL_VERSION', 5, 'CREATE', '新增原始数据 V2（标注修正）', '2026-11-22 15:10:00'),
(5, 'ACCESS_REQUEST', 1, 'APPROVE', '批准代码 V1 的访问申请', '2026-11-10 15:20:00'),
(8, 'BATCH', 3, 'INITIATE', '发起第 1 轮确认（第二研究所对照论文）', '2026-11-26 09:00:00'),
(5, 'ACCESS_REQUEST', 4, 'REVOKE', '撤销结果文件的访问授权', '2026-12-03 10:00:00');
