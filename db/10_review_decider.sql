-- 旧库升级：为 review 增加结论人 decider_person_id。
-- 前置：先备份数据库和 uploads，暂停应用写入。
-- 顺序：08（仅 aeae3ba）→ 本脚本 → 06_triggers.sql → 09（仅尚未执行的库）→ 05_procedures.sql。
-- 旧结论人的回填依据：PASS 取 archive.archived_by，RETURN 取 batch.ended_by；
-- 不再用受理人 reviewer_person_id 猜测。无法用这两处核对的历史记录不会自动补，
-- 无可靠来源的记录会列出 review_id 后中止。人工核对后，在同一 MySQL 会话设置
-- @verified_review_deciders 为 JSON 数组，再 SOURCE 本脚本；详见部署说明。
-- 无结论（decision IS NULL）的记录不应保留结论人，旧回填残留会先清空，
-- 否则后面的 ck_review_decider 检查约束无法建立。
-- 本脚本可重复执行：列、外键、检查约束分别按需补建，适合从中断处继续。
USE paper_hj;

DROP PROCEDURE IF EXISTS migrate_review_decider;
DELIMITER $$
CREATE PROCEDURE migrate_review_decider()
BEGIN
    DECLARE v_bad INT DEFAULT 0;

    -- 1) 补列。旧表可能已被上一次迁移加过列，存在就跳过。
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = DATABASE() AND table_name = 'review'
          AND column_name = 'decider_person_id'
    ) THEN
        ALTER TABLE review
            ADD COLUMN decider_person_id BIGINT NULL
                COMMENT '作出审核结论的管理员（通过/退回时填写）' AFTER reviewer_person_id;
    END IF;

    -- 2) 无结论的记录不应存在结论人。早期迁移/人工曾留下的脏值先清空，
    --    否则后面补 CHECK 约束时会失败。
    UPDATE review
       SET decider_person_id = NULL
     WHERE decision IS NULL AND decider_person_id IS NOT NULL;

    -- 3) 只信任归档、正式退回或本次人工核对记录。旧脚本的非空回填值也须核验。
    DROP TEMPORARY TABLE IF EXISTS part4_review_decider_sources;
    CREATE TEMPORARY TABLE part4_review_decider_sources (PRIMARY KEY (review_id)) ENGINE=InnoDB AS
    SELECT r.review_id,
           COALESCE(a.archived_by, b.ended_by, p.person_id) AS decider_person_id
      FROM review r
      LEFT JOIN archive a ON r.decision = 'PASS' AND a.batch_id = r.batch_id
      LEFT JOIN batch b ON r.decision = 'RETURN' AND b.batch_id = r.batch_id AND b.status = 'RETURNED'
      LEFT JOIN JSON_TABLE(COALESCE(@verified_review_deciders, '[]'), '$[*]' COLUMNS (
          review_id BIGINT PATH '$.review_id' ERROR ON EMPTY ERROR ON ERROR,
          person_id BIGINT PATH '$.person_id' ERROR ON EMPTY ERROR ON ERROR
      )) v ON v.review_id = r.review_id
      LEFT JOIN person p ON p.person_id = v.person_id
     WHERE r.decision IS NOT NULL;

    -- 4) 回填前检查所有已结论记录，人工核对则通过会话显式提供结果。
    SELECT COUNT(*) INTO v_bad
      FROM part4_review_decider_sources
     WHERE decider_person_id IS NULL;
    IF v_bad > 0 THEN
        SELECT r.review_id, r.batch_id, r.decision, r.reviewer_person_id, r.decider_person_id
          FROM review r JOIN part4_review_decider_sources s USING (review_id)
         WHERE s.decider_person_id IS NULL
         ORDER BY r.review_id;
        DROP TEMPORARY TABLE part4_review_decider_sources;
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = '存在无法确定结论人的历史审核记录，请人工核对并设置 @verified_review_deciders 后重新执行本脚本。';
    END IF;
    UPDATE review r
    LEFT JOIN part4_review_decider_sources s USING (review_id)
       SET r.decider_person_id = s.decider_person_id
     WHERE NOT (r.decider_person_id <=> s.decider_person_id);
    DROP TEMPORARY TABLE part4_review_decider_sources;

    -- 5) 外键和检查约束分别补建，允许从上次中断处继续。
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'review'
          AND constraint_name = 'fk_review_decider'
    ) THEN
        ALTER TABLE review
            ADD CONSTRAINT fk_review_decider
                FOREIGN KEY (decider_person_id) REFERENCES person (person_id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.table_constraints
        WHERE constraint_schema = DATABASE() AND table_name = 'review'
          AND constraint_name = 'ck_review_decider'
    ) THEN
        ALTER TABLE review
            ADD CONSTRAINT ck_review_decider
                CHECK ((decision IS NULL AND decider_person_id IS NULL)
                    OR (decision IS NOT NULL AND decider_person_id IS NOT NULL));
    END IF;
END$$
DELIMITER ;

CALL migrate_review_decider();
DROP PROCEDURE IF EXISTS migrate_review_decider;
