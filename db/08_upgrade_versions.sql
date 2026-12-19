-- 仅用于从 aeae3ba 升级一次，先备份。遇到重复存储路径须先核对实际文件，禁止自动覆盖。
-- 本脚本只补 Tables/索引与数据；之后按 docs/部署说明.md 的旧库路径执行
-- 10_review_decider.sql → 06_triggers.sql → 09_normalize_batch_run.sql → 05_procedures.sql。
USE paper_hj;
ALTER TABLE material_version ADD UNIQUE KEY uk_storage_key (storage_key);

CREATE TABLE paper_version_result (
  paper_version_id BIGINT NOT NULL,
  result_id BIGINT NOT NULL,
  figure_no VARCHAR(50),
  conclusion VARCHAR(500),
  PRIMARY KEY (paper_version_id, result_id),
  FOREIGN KEY (paper_version_id) REFERENCES material_version(version_id),
  FOREIGN KEY (result_id) REFERENCES experiment_result(result_id)
) COMMENT='稿件当前引用，可在发起下一轮前调整';

CREATE TABLE batch_result (
  batch_id BIGINT NOT NULL,
  paper_version_id BIGINT NOT NULL,
  result_id BIGINT NOT NULL,
  figure_no VARCHAR(50),
  conclusion VARCHAR(500),
  PRIMARY KEY (batch_id, result_id),
  FOREIGN KEY (batch_id, paper_version_id) REFERENCES batch_material(batch_id, version_id),
  FOREIGN KEY (result_id) REFERENCES experiment_result(result_id)
) COMMENT='发起确认时的稿件、结果和图号，不随当前引用变化';

CREATE TABLE paper_maintainer (
  paper_id BIGINT NOT NULL,
  person_id BIGINT NOT NULL,
  PRIMARY KEY (paper_id, person_id),
  FOREIGN KEY (paper_id) REFERENCES paper(paper_id),
  FOREIGN KEY (person_id) REFERENCES person(person_id)
) COMMENT='负责人指定的本项目维护成员';

-- 仅从已冻结且只有一个稿件的批次恢复可证明的结果关联。缺失的运行、图号等不从最新版本猜测。
INSERT INTO batch_result (batch_id,paper_version_id,result_id)
SELECT br.batch_id, pv.vid, er.result_id
FROM batch_run br
JOIN experiment_result er ON er.run_id=br.run_id
JOIN batch_material bm ON bm.batch_id=br.batch_id AND bm.version_id=er.result_version_id
JOIN (SELECT batch_id, MIN(version_id) vid FROM batch_material
      WHERE LEFT(material_type_snap,6)='PAPER_' GROUP BY batch_id HAVING COUNT(*)=1) pv
  ON pv.batch_id=br.batch_id;
SELECT b.batch_id,b.status FROM batch b WHERE NOT EXISTS
  (SELECT 1 FROM batch_result r WHERE r.batch_id=b.batch_id);
-- 接着依次执行 10_review_decider.sql、06_triggers.sql、09_normalize_batch_run.sql
-- （仅在尚未执行过 09 时）和 05_procedures.sql。无法还原的旧批次保留原状。
-- 新版 06 的审核触发器引用 review.decider_person_id，所以 10 必须在 06 之前。
