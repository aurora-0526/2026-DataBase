-- =============================================================================
-- 04 三类查询
-- 任务书要求：作者确认明细、研究所未完成确认论文、实验结果反向追溯，
--             体现关联、聚合及存在性判断。
-- 说明：以下语句中的 :batch_id / :institute_id / :version_id 为参数占位，
--       应用层以绑定参数传入；也可直接在 MySQL 客户端替换后执行。
-- =============================================================================
USE paper_hj;

-- ---------------------------------------------------------------- ① 作者确认明细
-- 关联：batch_author → person → confirmation（LEFT JOIN，未确认者也要列出）
-- 考核点：多表关联、LEFT JOIN 处理缺失行
SELECT
    ba.author_order                                AS 顺序,
    p.name                                         AS 姓名,
    p.employee_no                                  AS 工号,
    CASE ba.author_type WHEN 'INTERNAL' THEN '内部' ELSE '外部' END AS 类型,
    ba.is_corresponding                            AS 通讯作者,
    COALESCE(c.status, 'PENDING')                  AS 确认状态,
    c.confirmed_at                                 AS 确认时间,
    c.comment                                      AS 意见
FROM batch_author ba
JOIN person p ON p.person_id = ba.person_id
LEFT JOIN confirmation c
       ON c.batch_id = ba.batch_id AND c.person_id = ba.person_id
WHERE ba.batch_id = :batch_id
ORDER BY ba.author_order;

-- ---------------------------------------------------------------- ② 研究所未完成确认论文
-- 聚合：COUNT 统计作者数与已确认数；存在性判断：NOT EXISTS 找出未确认作者
-- 只取未结束批次（open_key 非空）
SELECT
    p.paper_id,
    p.title,
    b.batch_id,
    b.round_no,
    b.status                                        AS 批次状态,
    COUNT(ba.person_id)                             AS 作者总数,
    SUM(CASE WHEN c.status = 'CONFIRMED' THEN 1 ELSE 0 END) AS 已确认数,
    GROUP_CONCAT(CASE WHEN c.status = 'CONFIRMED' THEN NULL ELSE p2.name END
                 ORDER BY ba.author_order SEPARATOR '、') AS 未确认作者
FROM paper p
JOIN batch b          ON b.paper_id = p.paper_id AND b.open_key IS NOT NULL
JOIN batch_author ba  ON ba.batch_id = b.batch_id
JOIN person p2        ON p2.person_id = ba.person_id
LEFT JOIN confirmation c
       ON c.batch_id = ba.batch_id AND c.person_id = ba.person_id
WHERE p.institute_id = :institute_id
GROUP BY p.paper_id, p.title, b.batch_id, b.round_no, b.status
HAVING 已确认数 < 作者总数
   AND EXISTS (
        SELECT 1 FROM batch_author x
        WHERE x.batch_id = b.batch_id
          AND NOT EXISTS (
              SELECT 1 FROM confirmation y
              WHERE y.batch_id = x.batch_id
                AND y.person_id = x.person_id
                AND y.status = 'CONFIRMED'
          )
   );

-- ---------------------------------------------------------------- ③ 实验结果反向追溯
-- 由结果版本反查：结果 → 运行 → 实际使用的代码 / 数据 / 配置 / 日志版本
-- 考核点：同一张 material_version 多次关联（别名），且必须取“运行时实际使用版本”
SELECT
    rv.file_name                                    AS 结果文件,
    er.figure_no                                    AS 图表编号,
    er.metric_value                                 AS 指标,
    er.conclusion                                   AS 结论,
    run.run_no                                      AS 运行序号,
    run.params_text                                 AS 参数,
    CONCAT(COALESCE(run.hw_env, ''), ' / ', COALESCE(run.sw_env, '')) AS 环境,
    cv.version_no                                   AS 代码版本,
    cv.file_name                                    AS 代码文件,
    dv.version_no                                   AS 数据版本,
    dv.file_name                                    AS 数据文件,
    dv.sha256                                       AS 数据摘要,
    gv.version_no                                   AS 配置版本,
    lv.version_no                                   AS 日志版本
FROM experiment_result er
JOIN experiment_run run       ON run.run_id = er.run_id
JOIN experiment_task task     ON task.task_id = run.task_id
JOIN material_version rv      ON rv.version_id = er.result_version_id
JOIN material_version cv      ON cv.version_id = run.code_version_id
JOIN material_version dv      ON dv.version_id = run.data_version_id
LEFT JOIN material_version gv ON gv.version_id = run.config_version_id
LEFT JOIN material_version lv ON lv.version_id = run.log_version_id
WHERE er.result_version_id = :version_id;

-- ---------------------------------------------------------------- 附：汇交总览视图的用法
SELECT * FROM v_handover_overview WHERE institute_id = :institute_id;

-- 按批次核对稿件的确切图号和运行说明，即使后续稿件修改也不读取当前引用。
SELECT x.batch_id,x.paper_version_id,pv.file_name,pv.version_no,x.figure_no,x.conclusion,
       er.result_version_id,er.run_id,br.params_snap,br.env_snap,br.code_version_id,
       br.data_version_id,r.config_version_id,r.log_version_id
FROM batch_result x
JOIN material_version pv ON pv.version_id=x.paper_version_id
JOIN experiment_result er ON er.result_id=x.result_id
JOIN batch_run br ON br.batch_id=x.batch_id AND br.run_id=er.run_id
JOIN experiment_run r ON r.run_id=br.run_id
WHERE x.batch_id=:batch_id;
