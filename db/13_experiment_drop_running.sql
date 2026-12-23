-- 旧库升级：删除“运行中”状态，运行一律在结束后登记。
-- 前置：先备份数据库和 uploads，暂停应用写入。
-- 顺序：… → 12_experiment_required.sql → 本脚本 → 06_triggers.sql → 05_procedures.sql。
--      删除历史“运行中”的运行需要先移除阻止删除的触发器，sp_check_snapshot 也不再判断运行中状态，
--      所以本脚本之后必须重新导入 06 和 05。
-- 新装由 01_schema.sql、06_triggers.sql 与 05_procedures.sql 直接包含这些定义，不执行本脚本。
-- 现有数据：“运行中”的运行没有结束时间，在新规则下不是有效记录。脚本会删除这类运行及其结果和
--          尚未冻结的稿件引用，实验任务保留。若这类运行已被冻结进批次（正常流程不会出现），
--          脚本会列出编号并中止，不修改任何结构。
-- 本脚本可重复执行：删除、列定义与检查约束分别按需处理，适合从中断处继续。
USE paper_hj;

DROP PROCEDURE IF EXISTS migrate_experiment_drop_running;
DELIMITER $$
CREATE PROCEDURE migrate_experiment_drop_running()
BEGIN
    DECLARE v_frozen INT DEFAULT 0;

    -- 1) 被批次冻结的运行中记录不能删：先列出并中止。
    SELECT COUNT(*) INTO v_frozen
      FROM experiment_run r
     WHERE r.run_status = 'RUNNING'
       AND (EXISTS (SELECT 1 FROM batch_run br WHERE br.run_id = r.run_id)
         OR EXISTS (SELECT 1 FROM experiment_result er
                      JOIN batch_result bres ON bres.result_id = er.result_id
                     WHERE er.run_id = r.run_id));
    IF v_frozen > 0 THEN
        SELECT r.run_id, r.task_id
          FROM experiment_run r
         WHERE r.run_status = 'RUNNING'
         ORDER BY r.run_id;
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = '存在已冻结进批次的运行中记录，请核对上方列表；未修改任何结构。';
    END IF;

    -- 2) 删除运行中的运行及其结果和尚未冻结的稿件引用。阻止删除的触发器定义在 06_triggers.sql。
    IF EXISTS (SELECT 1 FROM experiment_run WHERE run_status = 'RUNNING') THEN
        DROP TRIGGER IF EXISTS trg_experiment_result_no_delete;
        DROP TRIGGER IF EXISTS trg_experiment_run_no_delete;
        DELETE pvr FROM paper_version_result pvr
          JOIN experiment_result er ON er.result_id = pvr.result_id
          JOIN experiment_run r ON r.run_id = er.run_id
         WHERE r.run_status = 'RUNNING';
        DELETE er FROM experiment_result er
          JOIN experiment_run r ON r.run_id = er.run_id
         WHERE r.run_status = 'RUNNING';
        DELETE FROM experiment_run WHERE run_status = 'RUNNING';
    END IF;

    -- 3) 结束时间改为非空，状态枚举去掉 RUNNING。MODIFY 必须重复完整定义，否则列注释会丢失。
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = DATABASE() AND table_name = 'experiment_run'
          AND ((column_name = 'ended_at' AND is_nullable = 'YES')
            OR (column_name = 'run_status' AND column_type LIKE '%RUNNING%'))
    ) THEN
        ALTER TABLE experiment_run
            MODIFY COLUMN ended_at   DATETIME NOT NULL COMMENT '结束时间',
            MODIFY COLUMN run_status ENUM('SUCCESS','FAILED') NOT NULL DEFAULT 'SUCCESS' COMMENT '成功/失败';
    END IF;

    -- 4) 检查约束：去掉专门约束“运行中没有结束时间”的 ck_run_ended，时间先后约束不再需要允许空值。
    IF EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'ck_run_ended'
    ) THEN
        ALTER TABLE experiment_run DROP CHECK ck_run_ended;
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.table_constraints tc
          JOIN information_schema.check_constraints cc
            ON cc.constraint_schema = tc.constraint_schema AND cc.constraint_name = tc.constraint_name
        WHERE tc.constraint_schema = DATABASE() AND tc.table_name = 'experiment_run'
          AND tc.constraint_name = 'ck_run_time' AND cc.check_clause LIKE '%is null%'
    ) THEN
        ALTER TABLE experiment_run DROP CHECK ck_run_time;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'ck_run_time'
    ) THEN
        ALTER TABLE experiment_run
            ADD CONSTRAINT ck_run_time CHECK (ended_at >= started_at);
    END IF;
END$$
DELIMITER ;

CALL migrate_experiment_drop_running();
DROP PROCEDURE IF EXISTS migrate_experiment_drop_running;
