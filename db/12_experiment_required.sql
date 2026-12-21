-- 旧库升级：实验登记改为必填，并补上对应的检查约束。
-- 前置：先备份数据库和 uploads，暂停应用写入。
-- 顺序：… → 11_account_author_only.sql → 本脚本 → 06_triggers.sql → 05_procedures.sql。
--      两个实验引用校验触发器（trg_experiment_run_check / trg_experiment_result_check）
--      定义在 06_triggers.sql 里，所以本脚本之后必须重新导入 06。
-- 新装由 01_schema.sql 与 06_triggers.sql 直接包含这些定义，不执行本脚本。
-- 现有数据：运行与任务写入后不可修改，脚本不会替用户补填。存在不符合新规则的历史记录时，
--          脚本会列出 run_id / task_id 并中止，不修改任何结构。此类记录只能先移除
--          trg_experiment_run_no_update / trg_experiment_run_no_delete，删除后再重新导入 06 重建触发器。
-- 本脚本可重复执行：列定义与检查约束分别按需补建，适合从中断处继续。
USE paper_hj;

DROP PROCEDURE IF EXISTS migrate_experiment_required;
DELIMITER $$
CREATE PROCEDURE migrate_experiment_required()
BEGIN
    DECLARE v_bad_runs INT DEFAULT 0;
    DECLARE v_bad_tasks INT DEFAULT 0;

    -- 1) 先核对现有数据。新规则要求的字段若有空白，或状态与结束时间不匹配，都不能加非空约束。
    SELECT COUNT(*) INTO v_bad_runs
      FROM experiment_run
     WHERE config_version_id IS NULL OR log_version_id IS NULL
        OR NULLIF(TRIM(params_text), '') IS NULL
        OR NULLIF(TRIM(hw_env), '') IS NULL OR NULLIF(TRIM(sw_env), '') IS NULL
        OR started_at IS NULL
        OR (run_status = 'RUNNING' AND ended_at IS NOT NULL)
        OR (run_status <> 'RUNNING' AND ended_at IS NULL);
    SELECT COUNT(*) INTO v_bad_tasks
      FROM experiment_task
     WHERE NULLIF(TRIM(purpose), '') IS NULL
        OR NULLIF(TRIM(plan), '') IS NULL OR NULLIF(TRIM(metric), '') IS NULL;

    IF v_bad_runs > 0 OR v_bad_tasks > 0 THEN
        SELECT run_id, task_id, config_version_id, log_version_id, params_text,
               hw_env, sw_env, started_at, ended_at, run_status
          FROM experiment_run
         WHERE config_version_id IS NULL OR log_version_id IS NULL
            OR NULLIF(TRIM(params_text), '') IS NULL
            OR NULLIF(TRIM(hw_env), '') IS NULL OR NULLIF(TRIM(sw_env), '') IS NULL
            OR started_at IS NULL
            OR (run_status = 'RUNNING' AND ended_at IS NOT NULL)
            OR (run_status <> 'RUNNING' AND ended_at IS NULL)
         ORDER BY run_id;
        SELECT task_id, paper_id, purpose, plan, metric
          FROM experiment_task
         WHERE NULLIF(TRIM(purpose), '') IS NULL
            OR NULLIF(TRIM(plan), '') IS NULL OR NULLIF(TRIM(metric), '') IS NULL
         ORDER BY task_id;
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = '存在不符合必填规则的历史实验记录，请核对上方列表；未修改任何结构。';
    END IF;

    -- 2) 列改为非空。MODIFY 必须重复完整定义，否则列注释会丢失。
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = DATABASE() AND table_name = 'experiment_task'
          AND column_name = 'plan' AND is_nullable = 'YES'
    ) THEN
        ALTER TABLE experiment_task
            MODIFY COLUMN purpose VARCHAR(500) NOT NULL COMMENT '实验目的（兼作任务名称）',
            MODIFY COLUMN plan   TEXT NOT NULL COMMENT '实验方案',
            MODIFY COLUMN metric TEXT NOT NULL COMMENT '评价指标';
    END IF;

    -- config / log 两列参与外键。MySQL 不允许直接修改被外键引用的列（错误 1832），
    -- 所以先移除外键，改完列后按原名重建；每一步单独判断，中断后可从断点继续。
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = DATABASE() AND table_name = 'experiment_run'
          AND column_name IN ('config_version_id', 'log_version_id', 'params_text',
                              'hw_env', 'sw_env', 'started_at')
            AND is_nullable = 'YES'
    ) THEN
        IF EXISTS (
            SELECT 1 FROM information_schema.table_constraints
            WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
              AND constraint_name = 'fk_run_config' AND constraint_type = 'FOREIGN KEY'
        ) THEN
            ALTER TABLE experiment_run DROP FOREIGN KEY fk_run_config;
        END IF;
        IF EXISTS (
            SELECT 1 FROM information_schema.table_constraints
            WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
              AND constraint_name = 'fk_run_log' AND constraint_type = 'FOREIGN KEY'
        ) THEN
            ALTER TABLE experiment_run DROP FOREIGN KEY fk_run_log;
        END IF;
        ALTER TABLE experiment_run
            MODIFY COLUMN config_version_id BIGINT       NOT NULL COMMENT '实际使用的配置版本',
            MODIFY COLUMN params_text       TEXT         NOT NULL COMMENT '参数',
            MODIFY COLUMN hw_env            VARCHAR(500) NOT NULL COMMENT '硬件环境',
            MODIFY COLUMN sw_env            VARCHAR(500) NOT NULL COMMENT '软件环境',
            MODIFY COLUMN started_at        DATETIME     NOT NULL COMMENT '开始时间',
            MODIFY COLUMN ended_at          DATETIME     NULL     COMMENT '结束时间（运行中为空）',
            MODIFY COLUMN log_version_id    BIGINT       NOT NULL COMMENT '运行日志版本';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'fk_run_config' AND constraint_type = 'FOREIGN KEY'
    ) THEN
        ALTER TABLE experiment_run
            ADD CONSTRAINT fk_run_config FOREIGN KEY (config_version_id)
                REFERENCES material_version (version_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'fk_run_log' AND constraint_type = 'FOREIGN KEY'
    ) THEN
        ALTER TABLE experiment_run
            ADD CONSTRAINT fk_run_log FOREIGN KEY (log_version_id)
                REFERENCES material_version (version_id);
    END IF;

    -- 3) 检查约束分别补建，允许从上次中断处继续。
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_task'
          AND constraint_name = 'ck_task_text'
    ) THEN
        ALTER TABLE experiment_task
            ADD CONSTRAINT ck_task_text
                CHECK (CHAR_LENGTH(TRIM(purpose)) > 0
                   AND CHAR_LENGTH(TRIM(plan)) > 0
                   AND CHAR_LENGTH(TRIM(metric)) > 0);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'ck_run_params'
    ) THEN
        ALTER TABLE experiment_run
            ADD CONSTRAINT ck_run_params CHECK (CHAR_LENGTH(TRIM(params_text)) > 0);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'ck_run_env'
    ) THEN
        ALTER TABLE experiment_run
            ADD CONSTRAINT ck_run_env
                CHECK (CHAR_LENGTH(TRIM(hw_env)) > 0 AND CHAR_LENGTH(TRIM(sw_env)) > 0);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'experiment_run'
          AND constraint_name = 'ck_run_ended'
    ) THEN
        ALTER TABLE experiment_run
            ADD CONSTRAINT ck_run_ended
                CHECK ((run_status = 'RUNNING' AND ended_at IS NULL)
                    OR (run_status <> 'RUNNING' AND ended_at IS NOT NULL));
    END IF;
END$$
DELIMITER ;

CALL migrate_experiment_required();
DROP PROCEDURE IF EXISTS migrate_experiment_required;
