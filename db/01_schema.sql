-- =============================================================================
-- 科研论文原始数据汇交管理平台 —— 逻辑结构建表脚本（第一阶段）
-- 数据库：MySQL 8.0.16+（需支持 CHECK 约束与生成列）
-- 字符集：utf8mb4 / utf8mb4_0900_ai_ci
-- 执行顺序：本文件 → 02_init_data.sql → 03_views.sql → 05_procedures.sql → 06_triggers.sql
-- 说明：本阶段仅包含表、主外键、唯一/非空/CHECK 约束与索引；
--       视图、存储过程、触发器在后续阶段以独立脚本提交。
--       跨行/跨表才能判断的规则（如批次材料所属论文一致）在第五节注释中标注，
--       由第二阶段的触发器实现，脚本本身不假装声明式约束能覆盖它们。
-- =============================================================================

-- 注意：本脚本不再 DROP 数据库，避免误删同名的已有库。
--       如需在不含数据的开发环境重建，请先手动执行：DROP DATABASE paper_hj;
CREATE DATABASE IF NOT EXISTS paper_hj DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE paper_hj;

-- -----------------------------------------------------------------------------
-- 一、组织、人员与账号
-- -----------------------------------------------------------------------------

CREATE TABLE institute (
  institute_id      BIGINT       NOT NULL AUTO_INCREMENT COMMENT '研究所ID',
  name              VARCHAR(100) NOT NULL                COMMENT '研究所名称',
  intro             VARCHAR(500) NULL                    COMMENT '简介',
  leader_person_id  BIGINT       NULL                    COMMENT '负责人（人员ID，建表后补外键）',
  created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (institute_id),
  UNIQUE KEY uk_institute_name (name)
) ENGINE=InnoDB COMMENT='研究所';

CREATE TABLE person (
  person_id     BIGINT      NOT NULL AUTO_INCREMENT COMMENT '人员ID',
  institute_id  BIGINT      NOT NULL                COMMENT '所属研究所',
  name          VARCHAR(50) NOT NULL                COMMENT '姓名',
  employee_no   VARCHAR(30) NOT NULL                COMMENT '工号/学号',
  contact       VARCHAR(100) NULL                   COMMENT '联系方式',
  person_type   ENUM('INTERNAL','EXTERNAL') NOT NULL DEFAULT 'INTERNAL' COMMENT '内部成员/外部共同作者',
  title_grade   VARCHAR(50) NULL                    COMMENT '职称或年级',
  join_date     DATE        NULL                    COMMENT '加入时间',
  leave_date    DATE        NULL                    COMMENT '离所时间',
  status        ENUM('ACTIVE','LEFT') NOT NULL DEFAULT 'ACTIVE' COMMENT '在所状态（离所不删除档案）',
  created_at    DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (person_id),
  UNIQUE KEY uk_person_no (institute_id, employee_no),
  KEY idx_person_status (status),
  CONSTRAINT fk_person_institute FOREIGN KEY (institute_id) REFERENCES institute (institute_id),
  CONSTRAINT ck_person_dates CHECK (leave_date IS NULL OR join_date IS NULL OR leave_date >= join_date),
  CONSTRAINT ck_person_left CHECK (status <> 'LEFT' OR leave_date IS NOT NULL)
) ENGINE=InnoDB COMMENT='人员档案（与登录账号分离）';

ALTER TABLE institute
  ADD CONSTRAINT fk_institute_leader FOREIGN KEY (leader_person_id) REFERENCES person (person_id);

CREATE TABLE account (
  account_id     BIGINT       NOT NULL AUTO_INCREMENT COMMENT '账号ID',
  person_id      BIGINT       NOT NULL                COMMENT '绑定人员（一个人员一个账号）',
  login_name     VARCHAR(50)  NOT NULL                COMMENT '登录名',
  password_hash  VARCHAR(255) NOT NULL                COMMENT '口令散列',
  status         ENUM('ENABLED','AUTHOR_ONLY','DISABLED') NOT NULL DEFAULT 'ENABLED' COMMENT '启用/仅作者确认/停用',
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (account_id),
  UNIQUE KEY uk_account_person (person_id),
  UNIQUE KEY uk_account_login (login_name),
  CONSTRAINT fk_account_person FOREIGN KEY (person_id) REFERENCES person (person_id)
) ENGINE=InnoDB COMMENT='登录账号';

CREATE TABLE role (
  role_id    BIGINT      NOT NULL AUTO_INCREMENT,
  role_code  VARCHAR(30) NOT NULL COMMENT 'ADMIN/AUTHOR_OWNER/CO_AUTHOR/MAINTAINER/DATA_USER',
  role_name  VARCHAR(50) NOT NULL,
  PRIMARY KEY (role_id),
  UNIQUE KEY uk_role_code (role_code)
) ENGINE=InnoDB COMMENT='角色字典';

-- 权限变更历史：撤销不删除，用 revoked_at 保留历史；生成列保证"同一账号同一角色只有一条生效记录"
CREATE TABLE account_role (
  account_role_id BIGINT   NOT NULL AUTO_INCREMENT,
  account_id      BIGINT   NOT NULL,
  role_id         BIGINT   NOT NULL,
  granted_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  granted_by      BIGINT   NULL COMMENT '授权人（人员ID）',
  revoked_at      DATETIME NULL     COMMENT '撤销时间，NULL 表示当前生效',
  revoked_by      BIGINT   NULL,
  current_flag    TINYINT  GENERATED ALWAYS AS (IF(revoked_at IS NULL, 1, NULL)) STORED
                   COMMENT '仅用于唯一约束：生效记录为 1，已撤销为 NULL',
  PRIMARY KEY (account_role_id),
  UNIQUE KEY uk_account_role_active (account_id, role_id, current_flag),
  KEY idx_account_role_role (role_id),
  CONSTRAINT fk_ar_account FOREIGN KEY (account_id) REFERENCES account (account_id),
  CONSTRAINT fk_ar_role    FOREIGN KEY (role_id)    REFERENCES role (role_id),
  CONSTRAINT fk_ar_granted FOREIGN KEY (granted_by) REFERENCES person (person_id),
  CONSTRAINT fk_ar_revoked FOREIGN KEY (revoked_by) REFERENCES person (person_id),
  CONSTRAINT ck_ar_revoke  CHECK (revoked_at IS NULL OR revoked_at >= granted_at)
) ENGINE=InnoDB COMMENT='账号角色分配（含权限变更历史）';

-- -----------------------------------------------------------------------------
-- 二、论文与作者
-- -----------------------------------------------------------------------------

CREATE TABLE paper (
  paper_id           BIGINT       NOT NULL AUTO_INCREMENT COMMENT '论文ID',
  institute_id       BIGINT       NOT NULL COMMENT '主管研究所',
  owner_person_id    BIGINT       NOT NULL COMMENT '论文负责人',
  title              VARCHAR(200) NOT NULL,
  abstract           TEXT         NULL,
  keywords           VARCHAR(200) NULL,
  research_field     VARCHAR(100) NULL COMMENT '研究方向',
  venue              VARCHAR(150) NULL COMMENT '投稿期刊或会议',
  submission_status  VARCHAR(30)  NOT NULL DEFAULT 'DRAFT' COMMENT '投稿状态（与汇交状态无关）',
  doi                VARCHAR(100) NULL,
  public_level       ENUM('PUBLIC','INSTITUTE','PROJECT','CUSTOM') NOT NULL DEFAULT 'INSTITUTE'
                      COMMENT '公开/研究所内部/项目成员/指定人员',
  current_archive_id BIGINT       NULL COMMENT '冗余：当前最新归档（归档事务内维护）',
  created_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (paper_id),
  KEY idx_paper_owner (owner_person_id),
  KEY idx_paper_institute (institute_id),
  KEY idx_paper_inst_owner (institute_id, owner_person_id) COMMENT '论文列表按负责人筛选',
  KEY idx_paper_submission (submission_status),
  CONSTRAINT fk_paper_institute FOREIGN KEY (institute_id)    REFERENCES institute (institute_id),
  CONSTRAINT fk_paper_owner     FOREIGN KEY (owner_person_id) REFERENCES person (person_id)
) ENGINE=InnoDB COMMENT='论文项目';

CREATE TABLE paper_author (
  paper_author_id BIGINT   NOT NULL AUTO_INCREMENT,
  paper_id        BIGINT   NOT NULL,
  person_id       BIGINT   NOT NULL,
  author_order    INT      NOT NULL COMMENT '作者顺序，从 1 开始',
  is_corresponding TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否通讯作者',
  affiliation     VARCHAR(150) NULL COMMENT '作者单位（署名单位快照）',
  PRIMARY KEY (paper_author_id),
  UNIQUE KEY uk_pa_paper_person (paper_id, person_id),
  UNIQUE KEY uk_pa_paper_order  (paper_id, author_order),
  CONSTRAINT fk_pa_paper  FOREIGN KEY (paper_id)  REFERENCES paper (paper_id),
  CONSTRAINT fk_pa_person FOREIGN KEY (person_id) REFERENCES person (person_id),
  CONSTRAINT ck_pa_order CHECK (author_order > 0)
) ENGINE=InnoDB COMMENT='论文—作者多对多关系（作者不重复、顺序不重复）';

-- -----------------------------------------------------------------------------
-- 三、材料与材料版本
-- -----------------------------------------------------------------------------

CREATE TABLE material (
  material_id    BIGINT       NOT NULL AUTO_INCREMENT COMMENT '逻辑材料ID',
  paper_id       BIGINT       NOT NULL,
  material_type  ENUM('PAPER_DRAFT','PAPER_SUBMISSION','PAPER_REVISION','PAPER_ACCEPTED','PAPER_FINAL',
                      'CODE','RAW_DATA','DATA_DICT','CONFIG','LOG','RESULT','FIGURE','NOTE') NOT NULL
                 COMMENT '论文稿/代码/原始数据/数据字典/配置/日志/结果/图表/说明',
  name           VARCHAR(150) NOT NULL COMMENT '材料名称',
  description    VARCHAR(500) NULL,
  created_by     BIGINT       NOT NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (material_id),
  KEY idx_material_paper_type (paper_id, material_type),
  CONSTRAINT fk_material_paper   FOREIGN KEY (paper_id)   REFERENCES paper (paper_id),
  CONSTRAINT fk_material_creator FOREIGN KEY (created_by) REFERENCES person (person_id)
) ENGINE=InnoDB COMMENT='逻辑材料（同一材料可有多版本）';

CREATE TABLE material_version (
  version_id    BIGINT       NOT NULL AUTO_INCREMENT COMMENT '材料版本ID',
  material_id   BIGINT       NOT NULL,
  version_no    INT          NOT NULL COMMENT '版本号，同一材料内唯一且递增',
  file_name     VARCHAR(255) NOT NULL,
  file_format   VARCHAR(20)  NULL,
  file_size     BIGINT       NULL COMMENT '字节',
  storage_key   VARCHAR(500) NOT NULL COMMENT '文件系统或对象存储路径（库内不存文件本体）',
  sha256        CHAR(64)     NOT NULL COMMENT '内容摘要值',
  uploader_id   BIGINT       NOT NULL,
  uploaded_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  change_note   VARCHAR(500) NULL COMMENT '修改说明',
  PRIMARY KEY (version_id),
  UNIQUE KEY uk_storage_key (storage_key),
  UNIQUE KEY uk_mv_material_version (material_id, version_no),
  KEY idx_mv_uploaded (material_id, uploaded_at),
  CONSTRAINT fk_mv_material FOREIGN KEY (material_id) REFERENCES material (material_id),
  CONSTRAINT fk_mv_uploader FOREIGN KEY (uploader_id) REFERENCES person (person_id),
  CONSTRAINT ck_mv_version CHECK (version_no > 0)
) ENGINE=InnoDB COMMENT='材料版本（只增不改，不得原地覆盖）';

-- -----------------------------------------------------------------------------
-- 四、汇交批次（快照区：发起确认后冻结）
-- -----------------------------------------------------------------------------

CREATE TABLE batch (
  batch_id            BIGINT       NOT NULL AUTO_INCREMENT COMMENT '批次ID',
  paper_id            BIGINT       NOT NULL,
  round_no            INT          NOT NULL COMMENT '轮次，同一论文内唯一',
  status              ENUM('DRAFT','PENDING_AUTHORS','READY_TO_SUBMIT','PENDING_REVIEW',
                           'IN_REVIEW','DISPUTED','RETURNED','WITHDRAWN','ARCHIVED') NOT NULL DEFAULT 'DRAFT'
                      COMMENT '草稿/待共同作者确认/确认完成待提交/待管理员审核/审核中/存在异议/退回修改/已撤回/已归档',
  initiator_person_id BIGINT       NOT NULL COMMENT '发起人（负责人）',
  created_at          DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  initiated_at        DATETIME     NULL COMMENT '发起确认时间（此刻内容冻结）',
  ended_at            DATETIME     NULL COMMENT '本轮结束时间',
  ended_by            BIGINT       NULL,
  end_reason          VARCHAR(500) NULL COMMENT '结束原因/退回意见摘要',
  -- 快照字段：冻结当时的论文信息，不随 paper 表变化
  snap_title          VARCHAR(200) NULL,
  snap_abstract       TEXT         NULL,
  snap_public_level   VARCHAR(20)  NULL,
  snap_author_count   INT          NULL COMMENT '本批次作者总数（确认进度分母）',
  open_key            BIGINT GENERATED ALWAYS AS (
                        CASE WHEN status IN ('DRAFT','PENDING_AUTHORS','READY_TO_SUBMIT',
                                             'PENDING_REVIEW','IN_REVIEW')
                             THEN paper_id END) STORED
                      COMMENT '仅用于唯一约束：未结束批次取 paper_id，已结束取 NULL',
  PRIMARY KEY (batch_id),
  UNIQUE KEY uk_batch_paper_round (paper_id, round_no),
  UNIQUE KEY uk_batch_open (open_key) COMMENT '每篇论文同一时间只允许一个未结束批次',
  KEY idx_batch_status (status),
  CONSTRAINT fk_batch_paper     FOREIGN KEY (paper_id) REFERENCES paper (paper_id),
  CONSTRAINT fk_batch_initiator FOREIGN KEY (initiator_person_id) REFERENCES person (person_id),
  CONSTRAINT fk_batch_ended_by  FOREIGN KEY (ended_by) REFERENCES person (person_id),
  CONSTRAINT ck_batch_round CHECK (round_no > 0),
  -- 已结束状态必须有结束时间；未结束状态不得提前写结束时间
  CONSTRAINT ck_batch_ended CHECK (
      (status IN ('DRAFT','PENDING_AUTHORS','READY_TO_SUBMIT','PENDING_REVIEW','IN_REVIEW') AND ended_at IS NULL)
   OR (status IN ('DISPUTED','RETURNED','WITHDRAWN','ARCHIVED') AND ended_at IS NOT NULL))
) ENGINE=InnoDB COMMENT='汇交批次（一轮一行，只增不改）';

CREATE TABLE batch_author (
  batch_id         BIGINT   NOT NULL,
  person_id        BIGINT   NOT NULL,
  author_order     INT      NOT NULL,
  is_corresponding TINYINT(1) NOT NULL DEFAULT 0,
  author_type      ENUM('INTERNAL','EXTERNAL') NOT NULL COMMENT '当时的内部/外部身份快照',
  affiliation      VARCHAR(150) NULL,
  PRIMARY KEY (batch_id, person_id),
  UNIQUE KEY uk_ba_order (batch_id, author_order),
  CONSTRAINT fk_ba_batch  FOREIGN KEY (batch_id)  REFERENCES batch (batch_id),
  CONSTRAINT fk_ba_person FOREIGN KEY (person_id) REFERENCES person (person_id),
  CONSTRAINT ck_ba_order CHECK (author_order > 0)
) ENGINE=InnoDB COMMENT='批次作者快照（确认记录只能指向本表）';

CREATE TABLE batch_material (
  batch_id           BIGINT      NOT NULL,
  version_id         BIGINT      NOT NULL COMMENT '指向具体材料版本，不指向材料或最新版本',
  material_type_snap VARCHAR(30) NULL COMMENT '当时的材料类型快照',
  PRIMARY KEY (batch_id, version_id),
  CONSTRAINT fk_bm_batch   FOREIGN KEY (batch_id)   REFERENCES batch (batch_id),
  CONSTRAINT fk_bm_version FOREIGN KEY (version_id) REFERENCES material_version (version_id)
) ENGINE=InnoDB COMMENT='批次材料清单（冻结）';

-- 注：batch_run（批次实验快照）依赖 experiment_run，见第五节末尾建表。

CREATE TABLE confirmation (
  confirmation_id BIGINT   NOT NULL AUTO_INCREMENT,
  batch_id        BIGINT   NOT NULL,
  person_id       BIGINT   NOT NULL,
  status          ENUM('CONFIRMED','WITHDRAWN','DISPUTED') NOT NULL COMMENT '当前有效确认状态',
  confirmed_at    DATETIME NULL,
  comment         VARCHAR(500) NULL COMMENT '意见；提出异议时必填',
  updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (confirmation_id),
  UNIQUE KEY uk_conf_batch_person (batch_id, person_id) COMMENT '同一批次同一作者仅一个当前有效状态',
  KEY idx_conf_person_status (person_id, status),
  KEY idx_conf_batch_status (batch_id, status) COMMENT '批次确认进度聚合',
  -- 关键约束：确认记录必须是本批次名单中的作者（复合外键，而不是两个独立外键）
  CONSTRAINT fk_conf_batch_author FOREIGN KEY (batch_id, person_id)
      REFERENCES batch_author (batch_id, person_id),
  CONSTRAINT ck_conf_dispute_reason CHECK (status <> 'DISPUTED' OR comment IS NOT NULL),
  CONSTRAINT ck_conf_confirmed_at  CHECK (status <> 'CONFIRMED' OR confirmed_at IS NOT NULL)
) ENGINE=InnoDB COMMENT='作者确认当前状态';

CREATE TABLE confirmation_log (
  log_id      BIGINT   NOT NULL AUTO_INCREMENT,
  batch_id    BIGINT   NOT NULL,
  person_id   BIGINT   NOT NULL,
  action      ENUM('CONFIRM','WITHDRAW','DISPUTE') NOT NULL,
  from_status VARCHAR(20) NULL,
  to_status   VARCHAR(20) NOT NULL,
  comment     VARCHAR(500) NULL,
  operated_by BIGINT   NOT NULL COMMENT '实际操作人（必须等于 person_id）',
  operated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (log_id),
  KEY idx_clog_batch (batch_id, person_id, operated_at),
  CONSTRAINT fk_clog_batch_author FOREIGN KEY (batch_id, person_id)
      REFERENCES batch_author (batch_id, person_id),
  CONSTRAINT fk_clog_operator FOREIGN KEY (operated_by) REFERENCES person (person_id),
  -- 操作人必须是被确认的作者本人，不得代确认（同一行可声明式校验）
  CONSTRAINT ck_clog_self CHECK (operated_by = person_id)
) ENGINE=InnoDB COMMENT='确认/撤回/异议操作历史（只增）';

CREATE TABLE review (
  review_id          BIGINT   NOT NULL AUTO_INCREMENT,
  batch_id           BIGINT   NOT NULL COMMENT '一个批次一条审核记录',
  reviewer_person_id BIGINT   NULL COMMENT '受理管理员（受理时填写）',
  decider_person_id  BIGINT   NULL COMMENT '作出审核结论的管理员（通过/退回时填写）',
  submitted_at       DATETIME NOT NULL COMMENT '负责人提交时间',
  accepted_at        DATETIME NULL     COMMENT '管理员受理时间',
  decision           ENUM('PASS','RETURN') NULL COMMENT '通过/退回，受理后填写',
  comment            VARCHAR(500) NULL,
  decided_at         DATETIME NULL,
  PRIMARY KEY (review_id),
  UNIQUE KEY uk_review_batch (batch_id),
  CONSTRAINT fk_review_batch    FOREIGN KEY (batch_id)           REFERENCES batch (batch_id),
  CONSTRAINT fk_review_reviewer FOREIGN KEY (reviewer_person_id) REFERENCES person (person_id),
  CONSTRAINT fk_review_decider  FOREIGN KEY (decider_person_id)  REFERENCES person (person_id),
  CONSTRAINT ck_review_decision CHECK ((decision IS NULL AND decided_at IS NULL)
                                    OR (decision IS NOT NULL AND decided_at IS NOT NULL)),
  -- 受理人与结论人可以不同；作出结论时必须留下结论人
  CONSTRAINT ck_review_decider CHECK ((decision IS NULL AND decider_person_id IS NULL)
                                   OR (decision IS NOT NULL AND decider_person_id IS NOT NULL)),
  -- 退回必须写明意见，否则作者无从修改
  CONSTRAINT ck_review_return_comment CHECK (decision IS NULL OR decision <> 'RETURN' OR comment IS NOT NULL),
  -- 时间顺序：提交 ≤ 受理 ≤ 结论
  CONSTRAINT ck_review_time CHECK ((accepted_at IS NULL OR accepted_at >= submitted_at)
                               AND (decided_at IS NULL OR decided_at >= submitted_at)
                               AND (decided_at IS NULL OR accepted_at IS NULL OR decided_at >= accepted_at))
) ENGINE=InnoDB COMMENT='管理员审核（受理/结论）';

CREATE TABLE archive (
  archive_id  BIGINT      NOT NULL AUTO_INCREMENT,
  batch_id    BIGINT      NOT NULL COMMENT '归档绑定获批批次',
  paper_id    BIGINT      NOT NULL COMMENT '冗余，便于按论文检索档案',
  archive_no  VARCHAR(50) NOT NULL COMMENT '档案编号',
  archived_by BIGINT      NOT NULL,
  archived_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (archive_id),
  UNIQUE KEY uk_archive_batch (batch_id) COMMENT '一个批次只能归档一次；论文可多次归档',
  UNIQUE KEY uk_archive_no (archive_no),
  KEY idx_archive_paper (paper_id, archived_at),
  CONSTRAINT fk_archive_batch FOREIGN KEY (batch_id)  REFERENCES batch (batch_id),
  CONSTRAINT fk_archive_paper FOREIGN KEY (paper_id)  REFERENCES paper (paper_id),
  CONSTRAINT fk_archive_user  FOREIGN KEY (archived_by) REFERENCES person (person_id)
) ENGINE=InnoDB COMMENT='归档档案（只增不改；归档不等于公开）';

-- -----------------------------------------------------------------------------
-- 五、实验任务、运行与结果
-- -----------------------------------------------------------------------------

CREATE TABLE experiment_task (
  task_id    BIGINT       NOT NULL AUTO_INCREMENT,
  paper_id   BIGINT       NOT NULL,
  purpose    VARCHAR(500) NOT NULL COMMENT '实验目的（兼作任务名称）',
  plan       TEXT         NOT NULL COMMENT '实验方案',
  metric     TEXT         NOT NULL COMMENT '评价指标',
  created_by BIGINT       NOT NULL,
  created_at DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (task_id),
  KEY idx_task_paper (paper_id),
  CONSTRAINT fk_task_paper   FOREIGN KEY (paper_id)   REFERENCES paper (paper_id),
  CONSTRAINT fk_task_creator FOREIGN KEY (created_by) REFERENCES person (person_id),
  -- 任务没有修改入口，目的、方案与评价指标须在登记时填写内容，只有空白的不接受
  CONSTRAINT ck_task_text CHECK (CHAR_LENGTH(TRIM(purpose)) > 0
                             AND CHAR_LENGTH(TRIM(plan)) > 0
                             AND CHAR_LENGTH(TRIM(metric)) > 0)
) ENGINE=InnoDB COMMENT='实验任务';

CREATE TABLE experiment_run (
  run_id            BIGINT      NOT NULL AUTO_INCREMENT,
  task_id           BIGINT      NOT NULL,
  run_no            INT         NOT NULL,
  code_version_id   BIGINT       NOT NULL COMMENT '实际使用的代码版本',
  data_version_id   BIGINT       NOT NULL COMMENT '实际使用的数据版本',
  config_version_id BIGINT       NOT NULL COMMENT '实际使用的配置版本',
  params_text       TEXT         NOT NULL COMMENT '参数',
  hw_env            VARCHAR(500) NOT NULL COMMENT '硬件环境',
  sw_env            VARCHAR(500) NOT NULL COMMENT '软件环境',
  started_at        DATETIME     NOT NULL COMMENT '开始时间',
  ended_at          DATETIME     NULL     COMMENT '结束时间（运行中为空）',
  run_status        ENUM('RUNNING','SUCCESS','FAILED') NOT NULL DEFAULT 'SUCCESS',
  log_version_id    BIGINT       NOT NULL COMMENT '运行日志版本',
  operator_person_id BIGINT      NOT NULL,
  created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (run_id),
  UNIQUE KEY uk_run_task_no (task_id, run_no),
  KEY idx_run_code (code_version_id),
  KEY idx_run_data (data_version_id),
  CONSTRAINT fk_run_task    FOREIGN KEY (task_id)           REFERENCES experiment_task (task_id),
  CONSTRAINT fk_run_code    FOREIGN KEY (code_version_id)   REFERENCES material_version (version_id),
  CONSTRAINT fk_run_data    FOREIGN KEY (data_version_id)   REFERENCES material_version (version_id),
  CONSTRAINT fk_run_config  FOREIGN KEY (config_version_id) REFERENCES material_version (version_id),
  CONSTRAINT fk_run_log     FOREIGN KEY (log_version_id)    REFERENCES material_version (version_id),
  CONSTRAINT fk_run_operator FOREIGN KEY (operator_person_id) REFERENCES person (person_id),
  CONSTRAINT ck_run_time CHECK (ended_at IS NULL OR started_at IS NULL OR ended_at >= started_at),
  -- 运行记录只增不改，登记时信息就须完整：参数与软硬件环境只有空白的不接受
  CONSTRAINT ck_run_params CHECK (CHAR_LENGTH(TRIM(params_text)) > 0),
  CONSTRAINT ck_run_env CHECK (CHAR_LENGTH(TRIM(hw_env)) > 0 AND CHAR_LENGTH(TRIM(sw_env)) > 0),
  -- 运行中的运行尚无结束时间；成功或失败的运行必须写明结束时间
  CONSTRAINT ck_run_ended CHECK ((run_status = 'RUNNING' AND ended_at IS NULL)
                             OR (run_status <> 'RUNNING' AND ended_at IS NOT NULL))
) ENGINE=InnoDB COMMENT='实验运行（记录实际使用版本，不可被最新版本替代）';
-- 注：四个版本外键只保证版本存在；“类型正确且属于本论文”是跨表规则，
--     由 06_triggers.sql 的 trg_experiment_run_check / trg_experiment_result_check 校验。

CREATE TABLE batch_run (
  batch_id        BIGINT NOT NULL,
  run_id          BIGINT NOT NULL,
  params_snap     TEXT   NULL COMMENT '当时的参数快照',
  env_snap        TEXT   NULL COMMENT '当时的软硬件环境快照',
  PRIMARY KEY (batch_id, run_id),
  KEY idx_br_run (run_id),
  CONSTRAINT fk_br_batch   FOREIGN KEY (batch_id)        REFERENCES batch (batch_id),
  CONSTRAINT fk_br_run     FOREIGN KEY (run_id)          REFERENCES experiment_run (run_id)
) ENGINE=InnoDB COMMENT='批次实验快照（参数、环境、版本关联，冻结）';

CREATE TABLE experiment_result (
  result_id         BIGINT      NOT NULL AUTO_INCREMENT,
  run_id            BIGINT      NOT NULL,
  result_version_id BIGINT      NOT NULL COMMENT '结果材料版本',
  metric_value      VARCHAR(500) NULL,
  figure_no         VARCHAR(50)  NULL COMMENT '论文中的图表编号',
  conclusion        VARCHAR(500) NULL COMMENT '结论说明',
  created_at        DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (result_id),
  UNIQUE KEY uk_result_run_version (run_id, result_version_id),
  KEY idx_result_version (result_version_id),
  CONSTRAINT fk_result_run     FOREIGN KEY (run_id)            REFERENCES experiment_run (run_id),
  CONSTRAINT fk_result_version FOREIGN KEY (result_version_id) REFERENCES material_version (version_id)
) ENGINE=InnoDB COMMENT='实验结果（反向追溯入口）';

-- -----------------------------------------------------------------------------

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

-- 六、共享授权与审计
-- -----------------------------------------------------------------------------

CREATE TABLE access_request (
  request_id          BIGINT      NOT NULL AUTO_INCREMENT,
  applicant_person_id BIGINT      NOT NULL,
  paper_id            BIGINT      NOT NULL,
  reason              VARCHAR(500) NOT NULL COMMENT '申请理由',
  status              ENUM('PENDING','APPROVED','REJECTED','REVOKED') NOT NULL DEFAULT 'PENDING'
                      COMMENT '待审批/已批准/已驳回/已撤销（提高项：授权撤销）',
  reviewer_person_id  BIGINT      NULL,
  reviewed_at         DATETIME    NULL,
  comment             VARCHAR(500) NULL COMMENT '审批意见',
  revoked_at          DATETIME    NULL COMMENT '授权撤销时间（提高项）',
  revoked_by          BIGINT      NULL COMMENT '撤销操作人（管理员）',
  created_at          DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (request_id),
  KEY idx_req_applicant (applicant_person_id, status),
  KEY idx_req_status (status),
  CONSTRAINT fk_req_applicant FOREIGN KEY (applicant_person_id) REFERENCES person (person_id),
  CONSTRAINT fk_req_paper     FOREIGN KEY (paper_id)            REFERENCES paper (paper_id),
  CONSTRAINT fk_req_reviewer  FOREIGN KEY (reviewer_person_id)  REFERENCES person (person_id),
  CONSTRAINT fk_req_revoker   FOREIGN KEY (revoked_by)          REFERENCES person (person_id),
  -- 已审批的申请必须有审批人与审批时间
  CONSTRAINT ck_req_reviewed CHECK (status = 'PENDING'
                                OR (reviewer_person_id IS NOT NULL AND reviewed_at IS NOT NULL)),
  -- 只有已批准的申请才谈得上撤销，且必须记录撤销时间与操作人
  CONSTRAINT ck_req_revoked CHECK (status <> 'REVOKED'
                                OR (revoked_at IS NOT NULL AND revoked_by IS NOT NULL))
) ENGINE=InnoDB COMMENT='材料访问申请';

-- 授权精确到材料版本：申请 A 版本不等于获得 B 版本，也不随材料更新自动扩大
CREATE TABLE access_request_item (
  request_id  BIGINT  NOT NULL,
  version_id  BIGINT  NOT NULL,
  granted     TINYINT(1) NOT NULL DEFAULT 0 COMMENT '该版本是否获准',
  valid_until DATE    NULL COMMENT '授权有效期（提高项预留）',
  PRIMARY KEY (request_id, version_id),
  KEY idx_ari_version (version_id),
  CONSTRAINT fk_ari_request FOREIGN KEY (request_id) REFERENCES access_request (request_id),
  CONSTRAINT fk_ari_version FOREIGN KEY (version_id) REFERENCES material_version (version_id)
) ENGINE=InnoDB COMMENT='申请明细与按版本的授权范围';

-- 下载日志：下载统计与授权使用情况审计（提高项）
CREATE TABLE download_log (
  download_id   BIGINT      NOT NULL AUTO_INCREMENT,
  version_id    BIGINT      NOT NULL COMMENT '被下载的材料版本',
  person_id     BIGINT      NOT NULL COMMENT '下载人',
  request_id    BIGINT      NULL COMMENT '若通过授权申请下载，记录来源申请；内部成员为空',
  ip_addr       VARCHAR(45) NULL COMMENT '来源地址',
  downloaded_at DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (download_id),
  KEY idx_dl_version (version_id, downloaded_at),
  KEY idx_dl_person (person_id, downloaded_at),
  KEY idx_dl_request (request_id),
  CONSTRAINT fk_dl_version FOREIGN KEY (version_id) REFERENCES material_version (version_id),
  CONSTRAINT fk_dl_person  FOREIGN KEY (person_id)  REFERENCES person (person_id),
  CONSTRAINT fk_dl_request FOREIGN KEY (request_id) REFERENCES access_request (request_id)
) ENGINE=InnoDB COMMENT='材料下载日志（只增，用于下载统计）';

CREATE TABLE operation_log (
  log_id             BIGINT      NOT NULL AUTO_INCREMENT,
  operator_person_id BIGINT      NOT NULL,
  object_type        VARCHAR(40) NOT NULL COMMENT '对象类型：BATCH/CONFIRMATION/MATERIAL_VERSION/REVIEW/...',
  object_id          BIGINT      NOT NULL,
  action             VARCHAR(40) NOT NULL COMMENT '操作类型',
  detail             TEXT        NULL COMMENT '变更摘要',
  created_at         DATETIME    NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (log_id),
  KEY idx_oplog_object (object_type, object_id),
  KEY idx_oplog_operator (operator_person_id, created_at),
  KEY idx_oplog_time (created_at),
  CONSTRAINT fk_oplog_operator FOREIGN KEY (operator_person_id) REFERENCES person (person_id)
) ENGINE=InnoDB COMMENT='操作日志（审计）';

-- -----------------------------------------------------------------------------
-- 七、表间补全外键（循环引用，需在 archive 建表后追加）
-- -----------------------------------------------------------------------------

-- paper.current_archive_id 是冗余的“当前最新档案”指针，必须指向真实存在的档案
ALTER TABLE paper
  ADD CONSTRAINT fk_paper_current_archive FOREIGN KEY (current_archive_id)
      REFERENCES archive (archive_id);

-- -----------------------------------------------------------------------------
-- 八、本阶段未以声明式约束表达、留给第二阶段触发器的规则
--   1. batch_material.version_id 所属的 material 必须属于 batch.paper_id（跨表，需触发器中查询校验）；
--   2. 通过 batch_run.run_id 引用不可变的实验运行，sp_check_snapshot 核对实际输入是否在清单内；
--   3. archive.paper_id 必须等于对应 batch.paper_id（跨表一致性，归档事务内写入并由触发器复核）；
--   4. access_request_item.granted=1 只能出现在申请已审批通过之后；
--   5. 材料版本只增不改、确认记录只增不改：由 BEFORE UPDATE 触发器拒绝修改；
--   6. 创建批次时，batch.initiator_person_id 必须等于 paper.owner_person_id
--      （任务书只允许论文负责人创建新批次，而“负责人”是论文级属性而非全局角色）。
-- 上述规则不在建表脚本中伪造为 CHECK，避免“看似约束、实际不生效”。
-- -----------------------------------------------------------------------------
