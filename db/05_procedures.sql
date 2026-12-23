-- =============================================================================
-- 05 存储过程（承担实际业务：条件校验 + 状态更新，事务内完成）
-- 约定：业务校验失败用 SIGNAL SQLSTATE '45000' 抛出，应用层按 errno 1644 提示。
-- 事务：写过程都使用 EXIT HANDLER，异常时先 ROLLBACK 再 RESIGNAL，
--       保证直接 CALL 中途失败时也不会残留已写了一半的审核/归档记录。
-- =============================================================================
USE paper_hj;

DROP PROCEDURE IF EXISTS sp_submit_batch;
DROP PROCEDURE IF EXISTS sp_accept_batch;
DROP PROCEDURE IF EXISTS sp_pass_batch;
DROP PROCEDURE IF EXISTS sp_return_batch;

DROP PROCEDURE IF EXISTS sp_check_snapshot;
DELIMITER $$

-- 创建和送审共用，校验每个运行的实际输入及每个结果的归属。
CREATE PROCEDURE sp_check_snapshot(IN bid BIGINT)
BEGIN
    DECLARE pid BIGINT;
    SELECT paper_id INTO pid FROM batch WHERE batch_id=bid;
    IF (SELECT COUNT(*) FROM batch_material WHERE batch_id=bid AND LEFT(material_type_snap,6)='PAPER_') <> 1
       OR NOT EXISTS (SELECT 1 FROM batch_run WHERE batch_id=bid)
       OR EXISTS (
           SELECT 1 FROM batch_material bm
           JOIN material_version mv USING(version_id) JOIN material m USING(material_id)
           WHERE bm.batch_id=bid AND (m.paper_id<>pid OR NOT (m.material_type <=> bm.material_type_snap))
       ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='请核对本论文的稿件版本、材料类型和实验运行。';
    END IF;

    IF EXISTS (
        SELECT 1 FROM batch_run br
        JOIN experiment_run r USING(run_id) JOIN experiment_task t USING(task_id)
        LEFT JOIN batch_material c ON c.batch_id=bid AND c.version_id=r.code_version_id AND c.material_type_snap='CODE'
        LEFT JOIN batch_material d ON d.batch_id=bid AND d.version_id=r.data_version_id AND d.material_type_snap='RAW_DATA'
        LEFT JOIN batch_material cfg ON cfg.batch_id=bid AND cfg.version_id=r.config_version_id AND cfg.material_type_snap='CONFIG'
        LEFT JOIN batch_material lg ON lg.batch_id=bid AND lg.version_id=r.log_version_id AND lg.material_type_snap='LOG'
        WHERE br.batch_id=bid AND (
            t.paper_id<>pid
            OR c.version_id IS NULL OR d.version_id IS NULL OR cfg.version_id IS NULL OR lg.version_id IS NULL
            OR r.started_at IS NULL OR r.ended_at IS NULL
            OR NULLIF(TRIM(r.hw_env),'') IS NULL OR NULLIF(TRIM(r.sw_env),'') IS NULL
            OR NULLIF(TRIM(br.params_snap),'') IS NULL OR NULLIF(TRIM(br.env_snap),'') IS NULL
            OR NOT EXISTS (SELECT 1 FROM batch_result x JOIN experiment_result er USING(result_id)
                           WHERE x.batch_id=bid AND er.run_id=r.run_id)
        )
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='请核对运行起止时间、参数、软硬件环境、代码、数据、配置、日志及结果。';
    END IF;

    IF EXISTS (
        SELECT 1 FROM batch_result x JOIN experiment_result er USING(result_id)
        LEFT JOIN batch_run br ON br.batch_id=bid AND br.run_id=er.run_id
        LEFT JOIN batch_material pv ON pv.batch_id=bid AND pv.version_id=x.paper_version_id AND LEFT(pv.material_type_snap,6)='PAPER_'
        LEFT JOIN batch_material rv ON rv.batch_id=bid AND rv.version_id=er.result_version_id AND rv.material_type_snap='RESULT'
        WHERE x.batch_id=bid AND (br.run_id IS NULL OR pv.version_id IS NULL OR rv.version_id IS NULL)
    ) OR EXISTS (
        SELECT 1 FROM batch_material bm WHERE bm.batch_id=bid AND bm.material_type_snap='RESULT'
          AND NOT EXISTS (SELECT 1 FROM batch_result x JOIN experiment_result er USING(result_id)
                          WHERE x.batch_id=bid AND er.result_version_id=bm.version_id)
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='结果与本批次稿件、运行或冻结版本不匹配。';
    END IF;
END$$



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

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT status, paper_id INTO v_status, v_paper
    FROM batch WHERE batch_id = p_batch FOR UPDATE;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;

    SELECT owner_person_id INTO v_owner FROM paper WHERE paper_id = v_paper;
    IF p_person IS NULL OR p_person <> v_owner THEN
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

    CALL sp_check_snapshot(p_batch);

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
    DECLARE v_paper BIGINT DEFAULT NULL;
    DECLARE v_institute BIGINT DEFAULT NULL;
    DECLARE v_submitted DATETIME DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT status, paper_id INTO v_status, v_paper
    FROM batch WHERE batch_id = p_batch FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;

    SELECT institute_id INTO v_institute FROM paper WHERE paper_id = v_paper;
    IF NOT EXISTS (
        SELECT 1
        FROM account a
        JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
        JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'ADMIN'
        JOIN person p ON p.person_id = a.person_id
        WHERE a.person_id = p_person
          AND a.status = 'ENABLED'
          AND p.institute_id = v_institute
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '仅本研究所管理员可以受理批次。';
    END IF;

    -- 管理员同时是这篇论文的负责人时不能自审，需由本所另一位管理员受理
    IF EXISTS (SELECT 1 FROM paper WHERE paper_id = v_paper AND owner_person_id = p_person) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '负责人不能受理自己论文的批次。';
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
    DECLARE v_institute BIGINT DEFAULT NULL;
    DECLARE v_accepted DATETIME DEFAULT NULL;
    DECLARE v_archive BIGINT DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    -- 事务外只读定位论文（batch.paper_id 创建后不变），事务内统一按
    -- paper → batch 的顺序加锁，与发起新批次/保存稿件引用的顺序一致。
    SELECT paper_id INTO v_paper FROM batch WHERE batch_id = p_batch;
    IF v_paper IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;

    START TRANSACTION;

    SELECT institute_id INTO v_institute FROM paper WHERE paper_id = v_paper FOR UPDATE;
    SELECT status INTO v_status FROM batch WHERE batch_id = p_batch FOR UPDATE;

    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM account a
        JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
        JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'ADMIN'
        JOIN person p ON p.person_id = a.person_id
        WHERE a.person_id = p_person
          AND a.status = 'ENABLED'
          AND p.institute_id = v_institute
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '仅本研究所管理员可以通过批次。';
    END IF;

    -- 管理员同时是这篇论文的负责人时不能自审，需由本所另一位管理员作出结论
    IF EXISTS (SELECT 1 FROM paper WHERE paper_id = v_paper AND owner_person_id = p_person) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '负责人不能通过自己论文的批次。';
    END IF;

    IF v_status <> 'IN_REVIEW' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次未处于审核中，不能作出通过结论。';
    END IF;

    SELECT accepted_at INTO v_accepted FROM review WHERE batch_id = p_batch;
    IF v_accepted IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次尚未受理，不能通过。';
    END IF;

    CALL sp_check_snapshot(p_batch);

    UPDATE review
       SET decision = 'PASS',
           decided_at = NOW(),
           decider_person_id = p_person
     WHERE batch_id = p_batch AND decision IS NULL;

    IF ROW_COUNT() = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该批次已作出审核结论，不能重复通过。';
    END IF;

    INSERT INTO archive (batch_id, paper_id, archive_no, archived_by, archived_at)
    VALUES (p_batch, v_paper,
            CONCAT('DA-', DATE_FORMAT(NOW(), '%Y'), '-',
                   IF(p_batch < 10000, LPAD(p_batch, 4, '0'), CAST(p_batch AS CHAR))),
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
    DECLARE v_paper BIGINT DEFAULT NULL;
    DECLARE v_institute BIGINT DEFAULT NULL;
    DECLARE v_accepted DATETIME DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    START TRANSACTION;

    SELECT status, paper_id INTO v_status, v_paper
    FROM batch WHERE batch_id = p_batch FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '批次不存在。';
    END IF;

    SELECT institute_id INTO v_institute FROM paper WHERE paper_id = v_paper;
    IF NOT EXISTS (
        SELECT 1
        FROM account a
        JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
        JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'ADMIN'
        JOIN person p ON p.person_id = a.person_id
        WHERE a.person_id = p_person
          AND a.status = 'ENABLED'
          AND p.institute_id = v_institute
    ) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '仅本研究所管理员可以退回批次。';
    END IF;

    -- 管理员同时是这篇论文的负责人时不能自审，需由本所另一位管理员作出结论
    IF EXISTS (SELECT 1 FROM paper WHERE paper_id = v_paper AND owner_person_id = p_person) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '负责人不能退回自己论文的批次。';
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
           decider_person_id = p_person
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
