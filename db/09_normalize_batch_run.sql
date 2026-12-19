-- 仅用于尚未执行过本脚本的旧库，且只执行一次。先备份并暂停写入。
-- 前置：已执行 10_review_decider.sql 并导入 06_triggers.sql；成功后导入 05_procedures.sql。
-- 已执行过 09 的库请直接跳过：batch_run 已没有 code_version_id/data_version_id，
-- 重跑会读取已删除的列；本脚本的守卫会报错并拒绝继续，不修改任何数据。
USE paper_hj;

DROP PROCEDURE IF EXISTS migrate_batch_run_versions;
DELIMITER $$
CREATE PROCEDURE migrate_batch_run_versions()
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema=DATABASE() AND table_name='batch_run'
          AND column_name='code_version_id'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema=DATABASE() AND table_name='batch_run'
          AND column_name='data_version_id'
    ) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT='batch_run 已无旧版本列，说明 09 已执行或结构不符；请跳过本脚本并核对数据库结构。';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.triggers
        WHERE trigger_schema=DATABASE() AND event_object_table='experiment_run'
          AND trigger_name='trg_experiment_run_no_update'
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='先导入 06_triggers.sql，保护历史运行记录。';
    END IF;

    IF EXISTS (
        SELECT 1 FROM batch_run br LEFT JOIN experiment_run r USING(run_id)
        WHERE r.run_id IS NULL OR br.code_version_id<>r.code_version_id
           OR br.data_version_id<>r.data_version_id
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='实验版本不一致，请核对历史记录。未删除任何列。';
    END IF;

    ALTER TABLE batch_run
        DROP FOREIGN KEY fk_br_code, DROP FOREIGN KEY fk_br_data,
        DROP COLUMN code_version_id, DROP COLUMN data_version_id;
END$$
DELIMITER ;
CALL migrate_batch_run_versions();
DROP PROCEDURE migrate_batch_run_versions;
