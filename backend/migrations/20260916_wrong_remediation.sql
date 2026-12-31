-- 错题驱动学习闭环：错题诊断与补救服务（WrongAnswerRemediationService）新增关联表。
-- 设计依据：《错题驱动学习闭环设计方案》V1.0（2026-09-10）8.3 节。
-- 原则：只新增表，不修改 wrong_book / knowledge_state / learning_events 既有字段含义。
-- 该 DDL 与服务内 _ensure_tables() 保持一致，二者可重复执行。

-- 错因诊断结果（每题错题一条，覆盖式更新）
CREATE TABLE IF NOT EXISTS wrong_diagnoses (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  wrong_id INT NOT NULL COMMENT '错题记录ID（wrong_book.id）',
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  question_id INT NOT NULL,
  error_type VARCHAR(40) NOT NULL COMMENT '8类错因之一',
  confidence DECIMAL(6,5) NOT NULL DEFAULT 0 COMMENT '诊断置信度 0-1',
  diagnosis VARCHAR(1000) NOT NULL DEFAULT '' COMMENT '错因说明',
  missing_node_ids JSON DEFAULT NULL COMMENT '可能缺失的前置知识点（仅限已发布图谱当前节点及相邻节点）',
  evidence_json JSON DEFAULT NULL COMMENT '诊断证据列表',
  remediation_level INT NOT NULL DEFAULT 1 COMMENT '补救等级 1-3',
  source VARCHAR(20) NOT NULL DEFAULT 'rule' COMMENT '诊断来源 rule/ai',
  model_version VARCHAR(30) DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_wrong_diagnosis (wrong_id),
  INDEX idx_wrong_diagnosis_user (user_id, course_id),
  FOREIGN KEY (wrong_id) REFERENCES wrong_book(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='错因诊断结果';

-- 个性化补救包（分层讲解 + 补救状态机）
CREATE TABLE IF NOT EXISTS remediation_packages (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  wrong_id INT NOT NULL COMMENT '错题记录ID（wrong_book.id）',
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  question_id INT NOT NULL,
  remediation_state VARCHAR(20) NOT NULL DEFAULT 'pending'
    COMMENT 'pending/diagnosed/remediating/corrected/provisional_passed/stable/failed',
  cause_summary VARCHAR(500) DEFAULT NULL COMMENT '一句话错因',
  brief_explanation TEXT COMMENT '30秒快速理解',
  full_explanation TEXT COMMENT '完整概念讲解',
  evidence TEXT COMMENT '教材原文与图谱关系',
  focus_notes JSON DEFAULT NULL COMMENT '补充讲解：举例 example / 易混对比 compare（设计方案 5.3）',
  generation_basis JSON DEFAULT NULL COMMENT '生成依据（题目/知识点/来源）',
  status VARCHAR(20) NOT NULL DEFAULT 'ready' COMMENT 'ready/generating/failed',
  model_version VARCHAR(30) DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_wrong_package (wrong_id),
  INDEX idx_remediation_package_state (user_id, course_id, remediation_state),
  FOREIGN KEY (wrong_id) REFERENCES wrong_book(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='错题补救包与补救状态';

-- 补救包 ↔ 举一反三变式题关联
CREATE TABLE IF NOT EXISTS remediation_questions (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  wrong_id INT NOT NULL,
  package_id BIGINT DEFAULT NULL,
  question_id INT NOT NULL,
  variant_type VARCHAR(20) NOT NULL COMMENT 'isomorphic同构题/variant变式题/transfer迁移题',
  order_num INT NOT NULL DEFAULT 1,
  node_id VARCHAR(100) DEFAULT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_remediation_order (wrong_id, order_num),
  INDEX idx_remediation_questions_q (question_id),
  FOREIGN KEY (wrong_id) REFERENCES wrong_book(id) ON DELETE CASCADE,
  FOREIGN KEY (question_id) REFERENCES questions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='补救包与举一反三题目关联';

-- 学生补救作答记录
CREATE TABLE IF NOT EXISTS remediation_attempts (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  wrong_id INT NOT NULL,
  user_id INT NOT NULL,
  question_id INT NOT NULL,
  student_answer TEXT,
  is_correct BOOLEAN DEFAULT NULL,
  score DECIMAL(5,1) DEFAULT NULL,
  feedback TEXT,
  submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_remediation_attempt_wrong (wrong_id, submitted_at),
  FOREIGN KEY (wrong_id) REFERENCES wrong_book(id) ON DELETE CASCADE,
  FOREIGN KEY (question_id) REFERENCES questions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='补救作答记录';

-- ============================================================
-- 增量补列（老库已建过表时执行；若报 Duplicate column name 说明已补过，可忽略）
-- 服务内 _ensure_tables() 也会自动补列，此处供手工执行迁移时使用。
-- ============================================================
ALTER TABLE remediation_packages
  ADD COLUMN focus_notes JSON DEFAULT NULL
  COMMENT '补充讲解：举例 example / 易混对比 compare（设计方案 5.3）';
