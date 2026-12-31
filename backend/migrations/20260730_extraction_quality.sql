ALTER TABLE documents
  ADD COLUMN quality_score DECIMAL(5,2) DEFAULT NULL AFTER file_path,
  ADD COLUMN needs_review TINYINT(1) DEFAULT 0 AFTER quality_score,
  ADD COLUMN quality_report JSON DEFAULT NULL AFTER needs_review,
  ADD COLUMN workflow_stats JSON DEFAULT NULL AFTER quality_report;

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
