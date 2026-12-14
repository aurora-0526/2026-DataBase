-- 仅旧库升级一次。先备份并暂停写入，成功后重新导入 05_procedures.sql。
USE paper_hj;

DROP PROCEDURE IF EXISTS migrate_batch_run_versions;
DELIMITER $$
CREATE PROCEDURE migrate_batch_run_versions()
BEGIN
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
