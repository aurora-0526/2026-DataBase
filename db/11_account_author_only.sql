-- 为“离所/手工停用但仍需完成当前批次确认”的作者增加仅作者确认状态。
-- 现有账号数据保持原值，不改变任何 ENABLED/DISABLED 账号。
USE paper_hj;
ALTER TABLE account
  MODIFY COLUMN status ENUM('ENABLED','AUTHOR_ONLY','DISABLED')
  NOT NULL DEFAULT 'ENABLED'
  COMMENT '启用/仅作者确认/停用';
