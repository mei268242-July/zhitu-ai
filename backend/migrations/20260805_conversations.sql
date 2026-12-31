USE a10_knowledge_graph;

CREATE TABLE IF NOT EXISTS conversations (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  course_id INT NOT NULL,
  title VARCHAR(200) NOT NULL DEFAULT '新对话',
  category VARCHAR(100) DEFAULT NULL,
  status ENUM('active','closed') DEFAULT 'active',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  message_count INT DEFAULT 0,
  INDEX idx_user_course (user_id, course_id),
  FOREIGN KEY (user_id) REFERENCES users(id),
  FOREIGN KEY (course_id) REFERENCES courses(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 已有数据库若缺少该列，可执行下面两句；启动过程也会幂等补齐。
ALTER TABLE chat_history ADD COLUMN conversation_id INT DEFAULT NULL;
CREATE INDEX idx_chat_conversation ON chat_history(conversation_id);
