-- =============================================================================
-- 演示起点 5 · 第五部分（实验追溯、共享授权）
-- 起点状态：与初始演示数据相同，另外给论文 1 的“结果文件”追加一个 V2（版本号 12）。
--           现场可以在同一实验任务下追加第二次运行（数据选原始数据 V2、结果选结果文件 V2），
--           追溯图上两次运行各自连到自己当时实际使用的版本。
-- 执行顺序：01_schema.sql → 02_init_data.sql → 本文件 → 03_views.sql → 05 → 06
-- 说明：本文件在存储过程与触发器导入之前执行，审计日志按触发器的格式补写。
--       版本 12 的文件本体由 scripts/demo_start.py 生成占位文件。
-- 由 scripts/demo_start.py 自动执行，其中的库名会被替换成该起点的演示库。
-- =============================================================================
USE paper_hj;
SET NAMES utf8mb4;

INSERT INTO material_version (version_id, material_id, version_no, file_name, file_format, file_size,
                              storage_key, sha256, uploader_id, uploaded_at, change_note) VALUES
(12, 6, 2, 'res_metrics_V2.csv', 'csv', 13312, 'res_metrics_V2.csv',
 'e94a4f75dd28b83404a2b22f38eb58ac4c1f943c2e3bbfac4e779b0a94688eae',
 1, '2026-11-23 11:20:00', '补充 75% 监督强度的消融指标，对应论文图 4');
INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail, created_at) VALUES
(1, 'MATERIAL_VERSION', 12, 'CREATE', '材料 6 新增版本 V2，文件：res_metrics_V2.csv', '2026-11-23 11:20:00');
