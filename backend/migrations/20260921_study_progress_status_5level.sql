-- 2026-09-21 修复「标记掌握状态保存失败」
--
-- 现象：学生在知识图谱里点标记，前端弹「标记保存失败，已恢复原状态」。
-- 原因：study_progress.status 仍是三值 ENUM（mastered/learning/unfamiliar），
--       而学生端已改用五级量表（完全掌握/熟练/基本掌握/了解/未学习），
--       写入 aware / basic / proficient 时被 MySQL 截断：
--         (1265, "Data truncated for column 'status' at row 1")
--       → 写入失败 → 前端回滚。
--
-- 处理：把三个新值**追加**到 ENUM 末尾，原有 3 个值的顺序/索引保持不变，
--       避免 ALTER 过程中既有数据的值映射发生偏移（现有数据全部是旧三值）。
ALTER TABLE study_progress
  MODIFY COLUMN status
  ENUM('mastered','learning','unfamiliar','aware','basic','proficient')
  NOT NULL DEFAULT 'unfamiliar';
