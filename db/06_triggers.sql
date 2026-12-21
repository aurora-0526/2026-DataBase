-- =============================================================================
-- 06 触发器与审计
-- 任务书要求：至少使用一个触发器记录关键数据变更；作者确认、材料新增版本、
--             审核结论均应留有审计记录。
-- 可重复导入：先删除再创建。旧库执行 db/12_experiment_required.sql 后需重新导入本文件。
-- =============================================================================
USE paper_hj;

DROP TRIGGER IF EXISTS trg_confirmation_audit;
DROP TRIGGER IF EXISTS trg_material_version_immutable;
DROP TRIGGER IF EXISTS trg_material_version_audit;
DROP TRIGGER IF EXISTS trg_review_decision_audit;
DROP TRIGGER IF EXISTS trg_experiment_run_check;
DROP TRIGGER IF EXISTS trg_experiment_result_check;

DELIMITER $$

-- 作者确认/撤回/异议：写入操作日志（只增）
CREATE TRIGGER trg_confirmation_audit
AFTER INSERT ON confirmation
FOR EACH ROW
BEGIN
    INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
    VALUES (NEW.person_id, 'CONFIRMATION', NEW.confirmation_id, NEW.status,
            CONCAT('批次 ', NEW.batch_id, ' 的确认状态变为 ', NEW.status,
                   CASE WHEN NEW.comment IS NULL THEN '' ELSE CONCAT('，说明：', NEW.comment) END));
END$$

-- 材料版本只增不改：历史版本不得原地覆盖
CREATE TRIGGER trg_material_version_immutable
BEFORE UPDATE ON material_version
FOR EACH ROW
BEGIN
    SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = '材料版本只增不改：请新增版本，而不是修改历史版本。';
END$$

-- 材料新增版本留痕：上传形成新版本时自动写审计日志（只增）
CREATE TRIGGER trg_material_version_audit
AFTER INSERT ON material_version
FOR EACH ROW
BEGIN
    INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
    VALUES (NEW.uploader_id, 'MATERIAL_VERSION', NEW.version_id, 'CREATE',
            CONCAT('材料 ', NEW.material_id, ' 新增版本 V', NEW.version_no,
                   '，文件：', NEW.file_name));
END$$

-- 审核结论留痕
CREATE TRIGGER trg_review_decision_audit
AFTER UPDATE ON review
FOR EACH ROW
BEGIN
    IF NEW.decision IS NOT NULL AND (OLD.decision IS NULL OR OLD.decision <> NEW.decision) THEN
        INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
        VALUES (COALESCE(NEW.decider_person_id, NEW.reviewer_person_id, OLD.reviewer_person_id),
                'REVIEW', NEW.review_id, NEW.decision,
                CONCAT('批次 ', NEW.batch_id, ' 审核结论：', NEW.decision,
                       CASE WHEN NEW.comment IS NULL THEN '' ELSE CONCAT('，意见：', NEW.comment) END));
    END IF;
END$$

-- 实验运行引用的版本必须类型正确并属于同一论文（完整性约束 C22）。
-- 四个版本外键只保证版本存在；这里在写入前比对所属材料的类型与论文，
-- 防止把数据版本填进代码版本，或引用其他论文的版本。
CREATE TRIGGER trg_experiment_run_check
BEFORE INSERT ON experiment_run
FOR EACH ROW
BEGIN
    DECLARE v_paper BIGINT DEFAULT NULL;
    SET v_paper = (SELECT paper_id FROM experiment_task WHERE task_id = NEW.task_id);
    IF v_paper IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '实验任务不存在。';
    END IF;
    -- 先单独提示未填的版本，避免把空值说成“类型不对”
    IF NEW.code_version_id IS NULL OR NEW.data_version_id IS NULL
       OR NEW.config_version_id IS NULL OR NEW.log_version_id IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '代码、数据、配置与日志版本均为必填。';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM material_version mv JOIN material m ON m.material_id = mv.material_id
                    WHERE mv.version_id = NEW.code_version_id
                      AND m.material_type = 'CODE' AND m.paper_id = v_paper) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '代码版本必须属于本论文且材料类型为 CODE。';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM material_version mv JOIN material m ON m.material_id = mv.material_id
                    WHERE mv.version_id = NEW.data_version_id
                      AND m.material_type = 'RAW_DATA' AND m.paper_id = v_paper) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '数据版本必须属于本论文且材料类型为 RAW_DATA。';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM material_version mv JOIN material m ON m.material_id = mv.material_id
                    WHERE mv.version_id = NEW.config_version_id
                      AND m.material_type = 'CONFIG' AND m.paper_id = v_paper) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '配置版本必须属于本论文且材料类型为 CONFIG。';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM material_version mv JOIN material m ON m.material_id = mv.material_id
                    WHERE mv.version_id = NEW.log_version_id
                      AND m.material_type = 'LOG' AND m.paper_id = v_paper) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '日志版本必须属于本论文且材料类型为 LOG。';
    END IF;
END$$

-- 实验结果引用的必须是本论文的结果版本，且挂在真实存在的运行上
CREATE TRIGGER trg_experiment_result_check
BEFORE INSERT ON experiment_result
FOR EACH ROW
BEGIN
    IF NOT EXISTS (SELECT 1 FROM experiment_run WHERE run_id = NEW.run_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '实验运行不存在。';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM experiment_run r
                    JOIN experiment_task t ON t.task_id = r.task_id
                    JOIN material_version mv ON mv.version_id = NEW.result_version_id
                    JOIN material m ON m.material_id = mv.material_id
                    WHERE r.run_id = NEW.run_id
                      AND m.material_type = 'RESULT' AND m.paper_id = t.paper_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '结果版本必须属于本论文且材料类型为 RESULT。';
    END IF;
END$$

DELIMITER ;

DROP TRIGGER IF EXISTS trg_material_version_no_delete;
CREATE TRIGGER trg_material_version_no_delete BEFORE DELETE ON material_version
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_experiment_run_no_update;
CREATE TRIGGER trg_experiment_run_no_update BEFORE UPDATE ON experiment_run
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_experiment_run_no_delete;
CREATE TRIGGER trg_experiment_run_no_delete BEFORE DELETE ON experiment_run
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_experiment_result_no_update;
CREATE TRIGGER trg_experiment_result_no_update BEFORE UPDATE ON experiment_result
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_experiment_result_no_delete;
CREATE TRIGGER trg_experiment_result_no_delete BEFORE DELETE ON experiment_result
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_batch_result_no_update;
CREATE TRIGGER trg_batch_result_no_update BEFORE UPDATE ON batch_result
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_batch_result_no_delete;
CREATE TRIGGER trg_batch_result_no_delete BEFORE DELETE ON batch_result
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_batch_run_no_update;
CREATE TRIGGER trg_batch_run_no_update BEFORE UPDATE ON batch_run
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_batch_run_no_delete;
CREATE TRIGGER trg_batch_run_no_delete BEFORE DELETE ON batch_run
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_batch_material_no_update;
CREATE TRIGGER trg_batch_material_no_update BEFORE UPDATE ON batch_material
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';

DROP TRIGGER IF EXISTS trg_batch_material_no_delete;
CREATE TRIGGER trg_batch_material_no_delete BEFORE DELETE ON batch_material
FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='历史记录只读，请创建新版本、运行或批次。';
