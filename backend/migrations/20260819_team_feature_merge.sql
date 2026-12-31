-- 合并学情、论坛、做题三个分支后的兼容迁移。
-- 面向已经初始化过的数据库；全新数据库直接使用 backend/init.sql 即可。

ALTER TABLE chapter_sections
  ADD COLUMN IF NOT EXISTS planned_date DATE DEFAULT NULL COMMENT '计划上课日期',
  ADD COLUMN IF NOT EXISTS planned_hours INT DEFAULT NULL COMMENT '计划学时',
  ADD COLUMN IF NOT EXISTS actual_date DATE DEFAULT NULL COMMENT '实际上课日期',
  ADD COLUMN IF NOT EXISTS actual_hours INT DEFAULT NULL COMMENT '实际学时',
  ADD COLUMN IF NOT EXISTS semester VARCHAR(20) DEFAULT NULL COMMENT '学期/周次',
  ADD COLUMN IF NOT EXISTS status TINYINT DEFAULT 0 COMMENT '0未开始 1进行中 2已完成';

ALTER TABLE forum_posts
  ADD COLUMN IF NOT EXISTS topic_tag VARCHAR(255) DEFAULT NULL COMMENT '关联知识点标签，逗号分隔';
