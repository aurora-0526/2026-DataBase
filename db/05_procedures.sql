-- =============================================================================
-- 05 存储过程（承担实际业务：条件校验 + 状态更新，事务内完成）
-- 约定：业务校验失败用 SIGNAL SQLSTATE '45000' 抛出，应用层按 errno 1644 提示。
-- =============================================================================
USE paper_hj;

DROP PROCEDURE IF EXISTS sp_submit_batch;
DROP PROCEDURE IF EXISTS sp_accept_batch;
DROP PROCEDURE IF EXISTS sp_pass_batch;
DROP PROCEDURE IF EXISTS sp_return_batch;

DELIMITER $$

-- ---------------------------------------------------------------------------
-- 提交审核：锁定批次行 → 校验负责人、状态、全员确认 → 写审核记录 → 转待管理员审核
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_submit_batch(IN p_batch BIGINT, IN p_person BIGINT)
BEGIN
    DECLARE v_status VARCHAR(30) DEFAULT NULL;
    DECLARE v_paper BIGINT DEFAULT NULL;
    DECLARE v_owner BIGINT DEFAULT NULL;
    DECLARE v_total INT DEFAULT 0;
    DECLARE v_confirmed INT DEFAULT 0;

    START TRANSACTION;

    SELECT status, paper_id INTO v_status, v_paper
    FROM batch WHERE batch_id = p_batch FOR UPDATE;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;

    SELECT owner_person_id INTO v_owner FROM paper WHERE paper_id = v_paper;
    IF p_person <> v_owner THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '仅论文负责人可以提交审核。';
    END IF;

    IF v_status <> 'READY_TO_SUBMIT' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '当前状态不可提交（需为“确认完成待提交”）。';
    END IF;

    SELECT COUNT(*) INTO v_total FROM batch_author WHERE batch_id = p_batch;
    SELECT COUNT(*) INTO v_confirmed
    FROM confirmation WHERE batch_id = p_batch AND status = 'CONFIRMED';

    IF v_total = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '作者名单为空，不能提交审核。';
    END IF;
    IF v_confirmed < v_total THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '仍有作者未确认，不能提交审核。';
    END IF;

    INSERT INTO review (batch_id, submitted_at)
    VALUES (p_batch, NOW())
    ON DUPLICATE KEY UPDATE submitted_at = VALUES(submitted_at);

    UPDATE batch SET status = 'PENDING_REVIEW' WHERE batch_id = p_batch;

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- 受理：仅“待管理员审核”可受理，写受理人与受理时间，状态转审核中
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_accept_batch(IN p_batch BIGINT, IN p_person BIGINT)
BEGIN
    DECLARE v_status VARCHAR(30) DEFAULT NULL;
    DECLARE v_submitted DATETIME DEFAULT NULL;

    START TRANSACTION;

    SELECT status INTO v_status FROM batch WHERE batch_id = p_batch FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;
    IF v_status <> 'PENDING_REVIEW' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不在待受理状态，可能已受理或已结束。';
    END IF;

    SELECT submitted_at INTO v_submitted FROM review WHERE batch_id = p_batch;
    IF v_submitted IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该批次尚未提交审核，不能受理。';
    END IF;

    UPDATE review
       SET reviewer_person_id = p_person,
           accepted_at = NOW()
     WHERE batch_id = p_batch AND accepted_at IS NULL;

    IF ROW_COUNT() = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该批次已受理，不能重复受理。';
    END IF;

    UPDATE batch SET status = 'IN_REVIEW' WHERE batch_id = p_batch;

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- 通过并归档：仅“审核中”可作结论；写审核结论 → 生成档案 → 批次归档 → 论文指向当前档案
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_pass_batch(IN p_batch BIGINT, IN p_person BIGINT)
BEGIN
    DECLARE v_status VARCHAR(30) DEFAULT NULL;
    DECLARE v_paper BIGINT DEFAULT NULL;
    DECLARE v_accepted DATETIME DEFAULT NULL;
    DECLARE v_archive BIGINT DEFAULT NULL;

    START TRANSACTION;

    SELECT status, paper_id INTO v_status, v_paper
    FROM batch WHERE batch_id = p_batch FOR UPDATE;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;
    IF v_status <> 'IN_REVIEW' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次未处于审核中，不能作出通过结论。';
    END IF;

    SELECT accepted_at INTO v_accepted FROM review WHERE batch_id = p_batch;
    IF v_accepted IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次尚未受理，不能通过。';
    END IF;

    UPDATE review
       SET decision = 'PASS',
           decided_at = NOW(),
           reviewer_person_id = COALESCE(reviewer_person_id, p_person)
     WHERE batch_id = p_batch AND decision IS NULL;

    IF ROW_COUNT() = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该批次已作出审核结论，不能重复通过。';
    END IF;

    INSERT INTO archive (batch_id, paper_id, archive_no, archived_by, archived_at)
    VALUES (p_batch, v_paper,
            CONCAT('DA-', DATE_FORMAT(NOW(), '%Y'), '-', LPAD(p_batch, 4, '0')),
            p_person, NOW());

    SET v_archive = LAST_INSERT_ID();

    UPDATE batch
       SET status = 'ARCHIVED', ended_at = NOW(), ended_by = p_person,
           end_reason = '审核通过并归档'
     WHERE batch_id = p_batch;

    UPDATE paper SET current_archive_id = v_archive WHERE paper_id = v_paper;

    COMMIT;
END$$

-- ---------------------------------------------------------------------------
-- 退回修改：仅“审核中”可作结论；退回意见必须填写
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_return_batch(IN p_batch BIGINT, IN p_person BIGINT, IN p_comment VARCHAR(500))
BEGIN
    DECLARE v_status VARCHAR(30) DEFAULT NULL;
    DECLARE v_accepted DATETIME DEFAULT NULL;

    START TRANSACTION;

    SELECT status INTO v_status FROM batch WHERE batch_id = p_batch FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;
    IF v_status <> 'IN_REVIEW' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次未处于审核中，不能退回。';
    END IF;
    IF p_comment IS NULL OR CHAR_LENGTH(TRIM(p_comment)) < 4 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '退回意见至少填写 4 个字。';
    END IF;

    SELECT accepted_at INTO v_accepted FROM review WHERE batch_id = p_batch;
    IF v_accepted IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次尚未受理，不能退回。';
    END IF;

    UPDATE review
       SET decision = 'RETURN',
           comment = p_comment,
           decided_at = NOW(),
           reviewer_person_id = COALESCE(reviewer_person_id, p_person)
     WHERE batch_id = p_batch AND decision IS NULL;

    IF ROW_COUNT() = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该批次已作出审核结论，不能重复退回。';
    END IF;

    UPDATE batch
       SET status = 'RETURNED', ended_at = NOW(), ended_by = p_person, end_reason = p_comment
     WHERE batch_id = p_batch;

    COMMIT;
END$$

DELIMITER ;
