-- 上传任务状态持久化：进程重启后前端轮询可恢复进度。
CREATE TABLE IF NOT EXISTS upload_jobs (
  job_id VARCHAR(64) PRIMARY KEY COMMENT '上传任务ID',
  progress INT NOT NULL DEFAULT 0 COMMENT '进度 0-100',
  stage VARCHAR(32) NOT NULL DEFAULT 'waiting' COMMENT '阶段',
  message TEXT DEFAULT NULL COMMENT '进度说明',
  extra JSON DEFAULT NULL COMMENT '扩展字段(timeline/quality_report/workflow_stats/error等)',
  updated_at DOUBLE NOT NULL DEFAULT 0 COMMENT '更新时间戳(秒)'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='上传任务状态持久化';
