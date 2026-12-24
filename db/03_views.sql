-- =============================================================================
-- 03 视图
-- 任务书要求：至少建立一个汇交总览视图，展示当前批次、确认人数、作者总数、
--             审核状态及最近更新时间。
-- =============================================================================
USE paper_hj;

-- 汇交总览：每篇论文一行，取最近一轮批次
-- last_activity_at 取发起、结束、审核结论与最近一次确认类操作（确认/撤回/异议，见只增的 confirmation_log）中最晚者
-- 论文列表页（/papers）直接读取本视图：最近一轮批次与确认进度的口径只在视图里定义一次
CREATE OR REPLACE VIEW v_handover_overview AS
SELECT
    p.paper_id,
    p.title,
    p.institute_id,
    i.name                                   AS institute_name,
    o.name                                   AS owner_name,
    b.batch_id,
    b.round_no,
    b.status                                 AS batch_status,
    COALESCE(b.snap_author_count, 0)         AS author_total,
    (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS batch_author_total,
    (SELECT COUNT(*) FROM confirmation c
      WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED')           AS confirmed_cnt,
    r.decision                               AS review_decision,
    r.accepted_at                            AS accepted_at,
    r.decided_at                             AS decided_at,
    b.initiated_at,
    b.ended_at,
    GREATEST(
        COALESCE(b.initiated_at, '1970-01-01'),
        COALESCE(b.ended_at, '1970-01-01'),
        COALESCE(r.decided_at, '1970-01-01'),
        COALESCE((SELECT MAX(cl.operated_at) FROM confirmation_log cl
                  WHERE cl.batch_id = b.batch_id), '1970-01-01')
    )                                        AS last_activity_at
FROM paper p
JOIN institute i ON i.institute_id = p.institute_id
JOIN person o ON o.person_id = p.owner_person_id
LEFT JOIN batch b ON b.batch_id = (
    SELECT b2.batch_id FROM batch b2 WHERE b2.paper_id = p.paper_id
    ORDER BY b2.round_no DESC LIMIT 1
)
LEFT JOIN review r ON r.batch_id = b.batch_id;

-- 论文版本视图：论文稿在多轮批次中的版本清单（逻辑设计里“论文版本”并入材料）
CREATE OR REPLACE VIEW v_paper_version AS
SELECT
    m.paper_id,
    mv.version_id,
    mv.version_no,
    mv.file_name,
    mv.sha256,
    mv.uploaded_at,
    up.name AS uploader_name,
    CASE WHEN EXISTS (
        SELECT 1 FROM batch_material bm WHERE bm.version_id = mv.version_id
    ) THEN 'FROZEN' ELSE 'DRAFT' END AS freeze_state
FROM material m
JOIN material_version mv ON mv.material_id = m.material_id
JOIN person up ON up.person_id = mv.uploader_id
WHERE m.material_type IN ('PAPER_DRAFT', 'PAPER_SUBMISSION', 'PAPER_REVISION',
                          'PAPER_ACCEPTED', 'PAPER_FINAL');
