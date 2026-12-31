-- ============================================
-- A10 知识图谱系统 - MySQL 初始化脚本
-- ============================================

CREATE DATABASE IF NOT EXISTS a10_knowledge_graph
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_unicode_ci;

USE a10_knowledge_graph;

-- 用户表
CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(20) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('teacher', 'student') NOT NULL DEFAULT 'student',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 课程表
CREATE TABLE IF NOT EXISTS courses (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(200) NOT NULL,
  teacher_id INT NOT NULL,
  description TEXT DEFAULT '',
  course_code VARCHAR(6) NOT NULL UNIQUE,
  dify_kb_id VARCHAR(100) DEFAULT '',
  node_count INT DEFAULT 0,
  student_count INT DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (teacher_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 选课关系表
CREATE TABLE IF NOT EXISTS enrollments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  enrolled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY unique_enrollment (user_id, course_id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 文档记录表
CREATE TABLE IF NOT EXISTS documents (
  id INT AUTO_INCREMENT PRIMARY KEY,
  course_id INT NOT NULL,
  filename VARCHAR(255) NOT NULL,
  file_type VARCHAR(20) NOT NULL,
  file_path VARCHAR(500) NOT NULL,
  quality_score DECIMAL(5,2) DEFAULT NULL,
  needs_review TINYINT(1) DEFAULT 0,
  quality_report JSON DEFAULT NULL,
  workflow_stats JSON DEFAULT NULL,
  uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 知识抽取人工抽样验证（用于赛题“准确率≥70%”测试报告）
CREATE TABLE IF NOT EXISTS extraction_validations (
  id INT AUTO_INCREMENT PRIMARY KEY,
  document_id INT NOT NULL,
  course_id INT NOT NULL,
  node_id VARCHAR(100) NOT NULL,
  reviewer_id INT NOT NULL,
  is_correct TINYINT(1) NOT NULL,
  notes VARCHAR(500) DEFAULT '',
  validated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY unique_document_node_validation (document_id, node_id),
  FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
  FOREIGN KEY (course_id) REFERENCES courses(id),
  FOREIGN KEY (reviewer_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 学习进度表（双写 MySQL 侧）
CREATE TABLE IF NOT EXISTS study_progress (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  node_id VARCHAR(100) NOT NULL,
  -- 五级掌握量表：完全掌握 / 熟练 / 基本掌握 / 了解 / 未学习
  -- （mastered/learning/unfamiliar 为旧三值，保留兼容，索引位置不变）
  status ENUM('mastered', 'learning', 'unfamiliar', 'aware', 'basic', 'proficient') NOT NULL DEFAULT 'unfamiliar',
  exam_scope TINYINT(1) DEFAULT 0,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY unique_progress (user_id, course_id, node_id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 多轮会话表（学生智能问答的归组、分类与侧边栏）
CREATE TABLE IF NOT EXISTS conversations (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  title VARCHAR(200) NOT NULL DEFAULT '新对话',
  category VARCHAR(100) DEFAULT NULL,
  channel VARCHAR(20) NOT NULL DEFAULT 'chat',
  status ENUM('active','closed') DEFAULT 'active',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  message_count INT DEFAULT 0,
  INDEX idx_user_course (user_id, course_id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 聊天记录表
CREATE TABLE IF NOT EXISTS chat_history (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  question TEXT NOT NULL,
  answer TEXT NOT NULL,
  analysis_steps TEXT DEFAULT NULL,
  mode VARCHAR(20) DEFAULT 'normal',
  topic_tag VARCHAR(255) DEFAULT NULL,
  conversation_id INT DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id),
  FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE SET NULL,
  INDEX idx_chat_conversation (conversation_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================
-- V2.0 新增表：章节、题库、试卷、论坛、错题本
-- ============================================

-- 章节表（章→节→知识点三级层级）
CREATE TABLE IF NOT EXISTS chapter_sections (
  id INT AUTO_INCREMENT PRIMARY KEY,
  course_id INT NOT NULL,
  parent_id INT DEFAULT NULL COMMENT 'NULL=章, 非NULL=节',
  title VARCHAR(200) NOT NULL,
  order_num INT DEFAULT 0,
  planned_date DATE DEFAULT NULL COMMENT '计划上课日期',
  planned_hours INT DEFAULT NULL COMMENT '计划学时',
  actual_date DATE DEFAULT NULL COMMENT '实际上课日期',
  actual_hours INT DEFAULT NULL COMMENT '实际学时',
  semester VARCHAR(20) DEFAULT NULL COMMENT '学期/周次',
  status TINYINT DEFAULT 0 COMMENT '0未开始 1进行中 2已完成',
  created_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (course_id) REFERENCES courses(id),
  FOREIGN KEY (parent_id) REFERENCES chapter_sections(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 上课记录表
CREATE TABLE IF NOT EXISTS teaching_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  teacher_id INT NOT NULL,
  course_id INT NOT NULL,
  chapter_id INT,
  section_id INT,
  node_id VARCHAR(100),
  notes TEXT,
  taught_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (teacher_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 题库表
CREATE TABLE IF NOT EXISTS questions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  course_id INT NOT NULL,
  type ENUM('choice','fill_blank','true_false','short_answer') NOT NULL,
  stem TEXT NOT NULL,
  options JSON COMMENT '选择题选项 ["A.xxx","B.xxx",...]',
  answer VARCHAR(500) NOT NULL,
  analysis TEXT COMMENT '解析',
  difficulty ENUM('easy','medium','hard') DEFAULT 'medium',
  source ENUM('ai','manual','import') DEFAULT 'manual',
  created_by INT,
  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW() ON UPDATE NOW(),
  FOREIGN KEY (course_id) REFERENCES courses(id),
  FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 题目↔知识点关联表
CREATE TABLE IF NOT EXISTS question_kp_tags (
  id INT AUTO_INCREMENT PRIMARY KEY,
  question_id INT NOT NULL,
  node_id VARCHAR(100) NOT NULL,
  FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 试卷表
CREATE TABLE IF NOT EXISTS exams (
  id INT AUTO_INCREMENT PRIMARY KEY,
  course_id INT NOT NULL,
  title VARCHAR(200) NOT NULL,
  description TEXT DEFAULT '',
  total_score INT DEFAULT 100,
  time_limit INT DEFAULT NULL COMMENT '时间限制（分钟），NULL 表示不限时',
  status ENUM('draft','published','closed') DEFAULT 'draft',
  exam_type ENUM('practice','exam') DEFAULT 'exam' COMMENT '练习/考试',
  deadline DATETIME DEFAULT NULL COMMENT '截止时间',
  allow_redo TINYINT(1) DEFAULT 0 COMMENT '是否允许重做',
  redo_limit INT DEFAULT NULL COMMENT '重做次数上限，NULL 表示不限',
  created_by INT NOT NULL,
  created_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (course_id) REFERENCES courses(id),
  FOREIGN KEY (created_by) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 试卷↔题目关联表
CREATE TABLE IF NOT EXISTS exam_questions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  exam_id INT NOT NULL,
  question_id INT NOT NULL,
  score INT NOT NULL,
  order_num INT DEFAULT 0,
  FOREIGN KEY (exam_id) REFERENCES exams(id) ON DELETE CASCADE,
  FOREIGN KEY (question_id) REFERENCES questions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 作答记录表
CREATE TABLE IF NOT EXISTS submissions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  exam_id INT COMMENT 'NULL=单题练习',
  question_id INT NOT NULL,
  student_answer TEXT NOT NULL,
  is_correct BOOLEAN,
  score DECIMAL(5,1),
  ai_feedback TEXT,
  ai_corrections TEXT,
  submitted_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (exam_id) REFERENCES exams(id),
  FOREIGN KEY (question_id) REFERENCES questions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 错题本表
CREATE TABLE IF NOT EXISTS wrong_book (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  question_id INT NOT NULL,
  wrong_count INT DEFAULT 1,
  last_wrong_at TIMESTAMP DEFAULT NOW(),
  is_redo_correct BOOLEAN DEFAULT FALSE,
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id),
  FOREIGN KEY (question_id) REFERENCES questions(id),
  UNIQUE KEY unique_wrong (user_id, question_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 论坛版块表
CREATE TABLE IF NOT EXISTS forum_sections (
  id INT AUTO_INCREMENT PRIMARY KEY,
  course_id INT NOT NULL,
  name VARCHAR(100) NOT NULL,
  description VARCHAR(500),
  order_num INT DEFAULT 0,
  created_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 论坛帖子表
CREATE TABLE IF NOT EXISTS forum_posts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  section_id INT NOT NULL,
  user_id INT NOT NULL,
  title VARCHAR(200) NOT NULL,
  content TEXT NOT NULL,
  is_pinned BOOLEAN DEFAULT FALSE,
  is_essence BOOLEAN DEFAULT FALSE,
  like_count INT DEFAULT 0,
  reply_count INT DEFAULT 0,
  view_count INT DEFAULT 0,
  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW() ON UPDATE NOW(),
  FOREIGN KEY (section_id) REFERENCES forum_sections(id),
  FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 论坛回复表
CREATE TABLE IF NOT EXISTS forum_replies (
  id INT AUTO_INCREMENT PRIMARY KEY,
  post_id INT NOT NULL,
  user_id INT NOT NULL,
  parent_reply_id INT DEFAULT NULL COMMENT '楼中楼回复',
  content TEXT NOT NULL,
  like_count INT DEFAULT 0,
  created_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (post_id) REFERENCES forum_posts(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (parent_reply_id) REFERENCES forum_replies(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 论坛点赞表
CREATE TABLE IF NOT EXISTS forum_likes (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  target_type ENUM('post','reply') NOT NULL,
  target_id INT NOT NULL,
  created_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (user_id) REFERENCES users(id),
  UNIQUE KEY unique_like (user_id, target_type, target_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 论坛收藏表
CREATE TABLE IF NOT EXISTS forum_favorites (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  post_id INT NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (post_id) REFERENCES forum_posts(id) ON DELETE CASCADE,
  UNIQUE KEY unique_favorite (user_id, post_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 论坛知识图谱附件
CREATE TABLE IF NOT EXISTS forum_attachments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  post_id INT NOT NULL,
  filename VARCHAR(255) NOT NULL,
  filepath VARCHAR(500) NOT NULL,
  file_size INT DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (post_id) REFERENCES forum_posts(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 通知表（V2 论坛通知功能）
CREATE TABLE IF NOT EXISTS notifications (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL COMMENT '接收者',
  type ENUM('reply','like') NOT NULL,
  post_id INT COMMENT '关联帖子',
  reply_id INT COMMENT '关联回复（回复通知时填写）',
  from_user_id INT NOT NULL COMMENT '触发者',
  content VARCHAR(200) COMMENT '通知摘要',
  is_read BOOLEAN DEFAULT FALSE,
  created_at TIMESTAMP DEFAULT NOW(),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (from_user_id) REFERENCES users(id),
  FOREIGN KEY (post_id) REFERENCES forum_posts(id) ON DELETE CASCADE,
  FOREIGN KEY (reply_id) REFERENCES forum_replies(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ============================================
-- 个性化学习路径 V1：证据、画像、路径版本与审计
-- ============================================

CREATE TABLE IF NOT EXISTS learning_events (
  event_id VARCHAR(40) PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  node_ids JSON,
  event_type VARCHAR(40) NOT NULL,
  value_json JSON,
  quality DECIMAL(6,5) NOT NULL DEFAULT 1,
  source_version VARCHAR(60),
  occurred_at DATETIME(3) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_learning_event_user_course_time (user_id, course_id, occurred_at),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS knowledge_state (
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  node_id VARCHAR(100) NOT NULL,
  mastery DECIMAL(6,5) NOT NULL,
  confidence DECIMAL(6,5) NOT NULL,
  review_due DECIMAL(6,5) NOT NULL DEFAULT 0,
  weak_score DECIMAL(6,5) NOT NULL DEFAULT 0,
  frustration DECIMAL(6,5) NOT NULL DEFAULT 0,
  state VARCHAR(20) NOT NULL,
  evidence_json JSON,
  model_version VARCHAR(30) NOT NULL,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (user_id, course_id, node_id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_paths (
  id VARCHAR(40) PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  mode VARCHAR(20) NOT NULL,
  learning_goal VARCHAR(500),
  status VARCHAR(20) DEFAULT 'active',
  graph_version VARCHAR(64),
  profile_version VARCHAR(64),
  algorithm_version VARCHAR(30),
  total_minutes INT DEFAULT 0,
  confidence DECIMAL(6,5) DEFAULT 0,
  request_json JSON,
  result_json JSON,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_learning_paths_user_course (user_id, course_id, created_at),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS learning_path_steps (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  path_id VARCHAR(40) NOT NULL,
  sequence_no INT NOT NULL,
  node_id VARCHAR(100) NOT NULL,
  task_type VARCHAR(30) NOT NULL,
  score DECIMAL(8,6),
  estimated_minutes INT,
  reason VARCHAR(1000),
  evidence_json JSON,
  completion_rule_json JSON,
  status VARCHAR(20) DEFAULT 'pending',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_path_sequence (path_id, sequence_no),
  FOREIGN KEY (path_id) REFERENCES learning_paths(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS teaching_rules (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  course_id INT NOT NULL,
  rule_type VARCHAR(30) NOT NULL,
  target_node_id VARCHAR(100),
  rule_value JSON,
  priority INT NOT NULL DEFAULT 100,
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (course_id) REFERENCES courses(id),
  INDEX idx_teaching_rules_course (course_id, enabled, priority)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
