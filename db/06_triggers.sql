-- =============================================================================
-- 06 触发器与审计
-- 任务书要求：至少使用一个触发器记录关键数据变更；作者确认、材料新增版本、
--             审核结论均应留有审计记录。
-- =============================================================================
USE paper_hj;

DROP TRIGGER IF EXISTS trg_confirmation_audit;
DROP TRIGGER IF EXISTS trg_material_version_immutable;
DROP TRIGGER IF EXISTS trg_material_version_audit;
DROP TRIGGER IF EXISTS trg_review_decision_audit;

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
